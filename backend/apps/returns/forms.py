from decimal import Decimal

from django import forms

from apps.orders.models import OrderItem, Payment


class ReturnCreateForm(forms.Form):
    order_item = forms.ModelChoiceField(
        label="주문 상품",
        queryset=OrderItem.objects.none(),
        empty_label="반품할 주문 상품을 선택하세요",
    )
    quantity = forms.IntegerField(label="반품 수량", min_value=1, initial=1)
    reason_code = forms.ChoiceField(
        label="반품 사유",
        choices=(
            ("CUSTOMER_CHANGE", "고객 변심"),
            ("DAMAGED", "파손"),
            ("WRONG_ITEM", "오배송"),
            ("QUALITY", "품질 이상"),
        ),
    )
    reason = forms.CharField(label="상세 사유", required=False, widget=forms.Textarea)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["order_item"].queryset = OrderItem.objects.select_related(
            "order", "order__customer_identity"
        ).order_by("-order__ordered_at", "external_item_id")

    def clean(self):
        cleaned = super().clean()
        item = cleaned.get("order_item")
        quantity = cleaned.get("quantity")
        if item is not None and quantity is not None:
            maximum = item.ordered_quantity - item.cancelled_quantity
            if quantity > maximum:
                self.add_error("quantity", f"주문 가능 수량 {maximum}개를 초과했습니다.")
        return cleaned


class RefundApprovalForm(forms.Form):
    approved_refund_amount = forms.DecimalField(
        label="승인 환불액",
        min_value=Decimal("0.01"),
        max_digits=14,
        decimal_places=2,
    )


class RefundRequestForm(forms.Form):
    payment = forms.ModelChoiceField(label="결제", queryset=Payment.objects.none())
    item_list_amount = forms.DecimalField(
        label="상품 기준액", min_value=Decimal("0"), max_digits=14, decimal_places=2
    )
    allocated_discount = forms.DecimalField(
        label="배분 할인", min_value=Decimal("0"), max_digits=14, decimal_places=2, initial=0
    )
    shipping_deduction = forms.DecimalField(
        label="반품 배송비", min_value=Decimal("0"), max_digits=14, decimal_places=2, initial=0
    )
    other_deduction = forms.DecimalField(
        label="기타 공제", min_value=Decimal("0"), max_digits=14, decimal_places=2, initial=0
    )

    def __init__(self, *args, return_request, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["payment"].queryset = Payment.objects.filter(
            order=return_request.order
        ).order_by("created_at")
        if return_request.approved_refund_amount is not None:
            self.fields["item_list_amount"].initial = return_request.approved_refund_amount
