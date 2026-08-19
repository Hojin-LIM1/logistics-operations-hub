from django import forms
from django.utils import timezone

from apps.inventory.models import InventoryMovement


class UploadFormBase(forms.Form):
    warehouse = forms.CharField(label="창고", max_length=80, initial="MAIN")
    file = forms.FileField(
        label="파일",
        help_text=".xlsx 또는 .csv (상품코드와 수량 열 필수)",
    )

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > 20 * 1024 * 1024:
            raise forms.ValidationError("파일은 20MB 이하여야 합니다.")
        if not upload.name.lower().endswith((".xlsx", ".csv")):
            raise forms.ValidationError("지원 형식은 .xlsx 또는 .csv입니다.")
        return upload


class PmsUploadForm(UploadFormBase):
    snapshot_at = forms.DateTimeField(
        label="PMS 기준 시각",
        initial=timezone.now,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        input_formats=["%Y-%m-%dT%H:%M"],
    )


class InboundUploadForm(UploadFormBase):
    file = forms.FileField(
        label="입고 대조 결과",
        help_text="입고 대조 앱이 만든 .xlsx/.csv. '일치 여부' 열이 있으면 일치 행만 반영합니다.",
    )


class ManualMovementForm(forms.Form):
    EVENT_CHOICES = [
        choice
        for choice in InventoryMovement.EventType.choices
        if choice[0] != InventoryMovement.EventType.REVERSAL
    ]

    warehouse = forms.CharField(label="창고", max_length=80, initial="MAIN")
    sku = forms.CharField(label="상품코드", max_length=100)
    location = forms.CharField(label="로케이션", max_length=100, required=False)
    lot_expiration = forms.CharField(label="LOT/유통기한", max_length=40, required=False)
    event_type = forms.ChoiceField(label="이벤트", choices=EVENT_CHOICES)
    quantity_delta = forms.IntegerField(
        label="증감 수량",
        help_text="입고는 양수, 출고는 음수로 입력합니다.",
    )
    source_id = forms.CharField(label="근거 문서번호", max_length=160)
    reason = forms.CharField(label="사유", widget=forms.Textarea, max_length=500)


class ReturnRestockForm(forms.Form):
    warehouse = forms.CharField(label="창고", max_length=80, initial="MAIN")
    location = forms.CharField(label="재입고 로케이션", max_length=100)
    lot_expiration = forms.CharField(label="LOT/유통기한", max_length=40, required=False)
    reason = forms.CharField(
        label="검수 메모",
        widget=forms.Textarea,
        max_length=500,
        initial="반품 검수 후 정상 재고 편입",
    )
