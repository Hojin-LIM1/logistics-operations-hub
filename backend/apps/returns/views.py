from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.outbox.runner import run_pending_jobs
from apps.refunds.services import RefundInputs, calculate_refund, request_refund
from apps.returns.forms import RefundApprovalForm, RefundRequestForm, ReturnCreateForm
from apps.returns.models import ReturnStatus
from apps.returns.selectors import for_operator
from apps.returns.services import ReturnItemInput, create_return, transition_return
from common.errors import DomainError
from common.run_history import append_history

STATUS_LABELS = dict(ReturnStatus.choices)
TRANSITION_ACTIONS = {
    "approve": (ReturnStatus.APPROVED, "반품 승인"),
    "request_pickup": (ReturnStatus.PICKUP_REQUESTED, "회수 요청"),
    "in_transit": (ReturnStatus.IN_TRANSIT, "회수 운송 시작"),
    "receive": (ReturnStatus.RECEIVED, "물류센터 입고"),
    "inspect": (ReturnStatus.INSPECTED, "검수 완료"),
    "reject": (ReturnStatus.REJECTED, "반품 거절"),
    "cancel": (ReturnStatus.CANCELLED, "반품 취소"),
}
NEXT_ACTIONS = {
    ReturnStatus.REQUESTED: (("approve", "승인"), ("reject", "거절"), ("cancel", "취소")),
    ReturnStatus.APPROVED: (("request_pickup", "회수 요청"), ("cancel", "취소")),
    ReturnStatus.PICKUP_REQUESTED: (("in_transit", "운송 시작"), ("receive", "바로 입고")),
    ReturnStatus.IN_TRANSIT: (("receive", "입고 확인"),),
    ReturnStatus.RECEIVED: (("inspect", "검수 완료"),),
    ReturnStatus.INSPECTED: (("reject", "검수 거절"),),
}


def _request_id(request) -> str:
    return getattr(request, "request_id", "") or request.headers.get("X-Request-ID", "")


def _is_operator(user: User) -> bool:
    return user.is_superuser or user.role in {
        User.Role.CS,
        User.Role.WAREHOUSE,
        User.Role.FINANCE,
        User.Role.ADMIN,
    }


@login_required
def dashboard(request):
    if not _is_operator(request.user):
        return HttpResponseForbidden("운영자 권한이 필요합니다.")
    returns = for_operator(request.user).prefetch_related("items", "refunds")[:100]
    return render(
        request,
        "operations/dashboard.html",
        {"returns": returns, "status_labels": STATUS_LABELS},
    )


@login_required
def create_return_view(request):
    if not _is_operator(request.user):
        return HttpResponseForbidden("운영자 권한이 필요합니다.")
    form = ReturnCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        item = form.cleaned_data["order_item"]
        try:
            result = create_return(
                customer_identity_id=item.order.customer_identity_id,
                order_id=item.order_id,
                items=[
                    ReturnItemInput(
                        order_item_id=item.id,
                        quantity=form.cleaned_data["quantity"],
                        reason_code=form.cleaned_data["reason_code"],
                    )
                ],
                idempotency_key=f"ui-{uuid4()}",
                reason=form.cleaned_data["reason"],
                actor=request.user,
                request_id=request.headers.get("X-Request-ID", ""),
            )
        except DomainError as exc:
            append_history(
                action="CREATE_RETURN",
                status="FAILED",
                summary=f"반품 접수가 거절되었습니다. ({exc.code})",
                request_id=_request_id(request),
                module="returns",
            )
            messages.error(request, f"{exc.code}: {exc.message}")
        else:
            append_history(
                action="CREATE_RETURN",
                status="SUCCEEDED",
                summary="반품 접수가 생성되었습니다.",
                entity_id=str(result.return_request.id),
                request_id=_request_id(request),
                module="returns",
            )
            messages.success(request, "반품 접수가 생성되었습니다.")
            return redirect("returns-operations:detail", return_id=result.return_request.id)
    return render(request, "operations/create_return.html", {"form": form})


@login_required
def return_detail(request, return_id):
    return_request = get_object_or_404(
        for_operator(request.user)
        .prefetch_related("items__order_item", "status_history", "refunds__payment"),
        pk=return_id,
    )
    approval_form = RefundApprovalForm(
        initial={"approved_refund_amount": return_request.expected_refund_amount}
    )
    refund_form = RefundRequestForm(return_request=return_request)
    return render(
        request,
        "operations/return_detail.html",
        {
            "return_request": return_request,
            "status_label": STATUS_LABELS.get(return_request.status, return_request.status),
            "next_actions": NEXT_ACTIONS.get(return_request.status, ()),
            "approval_form": approval_form,
            "refund_form": refund_form,
        },
    )


@require_POST
@login_required
def transition_view(request, return_id, action):
    return_request = get_object_or_404(for_operator(request.user), pk=return_id)
    try:
        if action == "approve_refund":
            form = RefundApprovalForm(request.POST)
            if not form.is_valid():
                messages.error(request, "승인 환불액을 확인해 주세요.")
                return redirect("returns-operations:detail", return_id=return_id)
            transition_return(
                return_id=return_request.id,
                to_status=ReturnStatus.REFUND_PENDING,
                actor=request.user,
                reason="운영 화면에서 환불 승인",
                approved_refund_amount=form.cleaned_data["approved_refund_amount"],
            )
        else:
            target, reason = TRANSITION_ACTIONS[action]
            transition_return(
                return_id=return_request.id,
                to_status=target,
                actor=request.user,
                reason=reason,
            )
    except KeyError:
        return HttpResponseForbidden("지원하지 않는 상태 변경입니다.")
    except DomainError as exc:
        append_history(
            action="TRANSITION_RETURN",
            status="FAILED",
            summary=f"상태 변경이 거절되었습니다. ({exc.code})",
            entity_id=str(return_request.id),
            request_id=_request_id(request),
            module="returns",
        )
        messages.error(request, f"{exc.code}: {exc.message}")
    else:
        return_request.refresh_from_db(fields=["status"])
        append_history(
            action="TRANSITION_RETURN",
            status="SUCCEEDED",
            summary=f"반품 상태가 {return_request.status}(으)로 변경되었습니다.",
            entity_id=str(return_request.id),
            request_id=_request_id(request),
            module="returns",
        )
        messages.success(request, "상태가 변경되었습니다.")
    return redirect("returns-operations:detail", return_id=return_id)


@require_POST
@login_required
def request_refund_view(request, return_id):
    return_request = get_object_or_404(for_operator(request.user), pk=return_id)
    form = RefundRequestForm(request.POST, return_request=return_request)
    if not form.is_valid():
        messages.error(request, "환불 계산 입력값을 확인해 주세요.")
        return redirect("returns-operations:detail", return_id=return_id)
    try:
        breakdown = calculate_refund(
            RefundInputs(
                item_list_amount=form.cleaned_data["item_list_amount"],
                allocated_discount=form.cleaned_data["allocated_discount"],
                shipping_deduction=form.cleaned_data["shipping_deduction"],
                other_deduction=form.cleaned_data["other_deduction"],
            )
        )
        request_refund(
            return_id=return_request.id,
            payment_id=form.cleaned_data["payment"].id,
            breakdown=breakdown,
            idempotency_key=f"ui-refund-{uuid4()}",
            actor=request.user,
        )
    except DomainError as exc:
        append_history(
            action="REQUEST_REFUND",
            status="FAILED",
            summary=f"환불 요청이 거절되었습니다. ({exc.code})",
            entity_id=str(return_request.id),
            request_id=_request_id(request),
            module="returns",
        )
        messages.error(request, f"{exc.code}: {exc.message}")
    else:
        append_history(
            action="REQUEST_REFUND",
            status="SUCCEEDED",
            summary="환불 요청이 Outbox에 등록되었습니다.",
            entity_id=str(return_request.id),
            request_id=_request_id(request),
            module="returns",
        )
        messages.success(request, "환불 요청이 Outbox에 등록되었습니다.")
    return redirect("returns-operations:detail", return_id=return_id)


@require_POST
@login_required
def process_outbox_view(request):
    if not request.user.is_superuser and request.user.role not in {
        User.Role.FINANCE,
        User.Role.ADMIN,
    }:
        return HttpResponseForbidden("재무 또는 관리자 권한이 필요합니다.")
    summary = run_pending_jobs(limit=50)
    append_history(
        action="PROCESS_OUTBOX",
        status="FAILED" if summary.failed or summary.lease_lost else "SUCCEEDED",
        summary=(
            f"Outbox 처리 {summary.processed}건, 성공 {summary.succeeded}건, "
            f"실패 {summary.failed}건, 임대 손실 {summary.lease_lost}건"
        ),
        request_id=_request_id(request),
        module="returns",
    )
    messages.success(
        request,
        f"Outbox {summary.processed}건 처리: 성공 {summary.succeeded}, 실패 {summary.failed}",
    )
    return redirect(request.POST.get("next") or "returns-operations:dashboard")
