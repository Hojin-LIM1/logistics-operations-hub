from django import forms

from apps.expiry.models import ExpiryAssessment, ExpiryPolicy, ShelfLifeReference


class ExpiryUploadForm(forms.Form):
    warehouse = forms.CharField(label="창고", max_length=80, initial="MAIN")
    file = forms.FileField(
        label="유통기한 표본 엑셀",
        help_text=".xlsx 파일의 '유통기한_표본' 시트를 우선 사용합니다.",
    )

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > 30 * 1024 * 1024:
            raise forms.ValidationError("파일은 30MB 이하여야 합니다.")
        if not upload.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("유통기한 표본은 .xlsx 파일만 지원합니다.")
        return upload


class ExpiryPolicyForm(forms.ModelForm):
    class Meta:
        model = ExpiryPolicy
        fields = (
            "history_months",
            "minimum_samples",
            "chilled_allowance_days",
            "ambient_allowance_days",
            "near_expiry_enabled",
            "near_expiry_ratio",
            "near_expiry_min_days",
        )
        labels = {
            "history_months": "이력 기간(개월)",
            "minimum_samples": "최소 표본수",
            "chilled_allowance_days": "냉장 허용일수",
            "ambient_allowance_days": "상온 허용일수",
            "near_expiry_enabled": "잔여기간 부족 판정 사용",
            "near_expiry_ratio": "최소 잔여비율(0~1)",
            "near_expiry_min_days": "최소 잔여일수",
        }


class AssessmentReviewForm(forms.Form):
    review_status = forms.ChoiceField(
        label="검토 결과",
        choices=ExpiryAssessment.ReviewStatus.choices,
    )
    review_memo = forms.CharField(
        label="검토 메모",
        max_length=2000,
        required=False,
        widget=forms.Textarea,
    )


class MfdsSearchForm(forms.Form):
    warehouse = forms.CharField(label="창고", max_length=80, initial="MAIN")
    sku = forms.CharField(label="내부 상품코드", max_length=100)
    product_name = forms.CharField(label="공식 상품명 검색", max_length=200, required=False)
    manufacturer = forms.CharField(label="제조사", max_length=200, required=False)
    report_no = forms.CharField(label="품목제조보고번호", max_length=80, required=False)

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("product_name") and not cleaned.get("report_no"):
            raise forms.ValidationError("상품명 또는 품목제조보고번호를 입력해 주세요.")
        return cleaned


class ManualReferenceForm(forms.ModelForm):
    class Meta:
        model = ShelfLifeReference
        fields = (
            "warehouse",
            "sku",
            "official_product_name",
            "manufacturer",
            "report_no",
            "barcode",
            "declared_text",
            "normalized_days",
        )
        labels = {
            "warehouse": "창고",
            "sku": "내부 상품코드",
            "official_product_name": "공식 상품명",
            "manufacturer": "제조사",
            "report_no": "품목제조보고번호",
            "barcode": "바코드",
            "declared_text": "표시 소비기한 원문",
            "normalized_days": "환산 일수",
        }

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("report_no") and not cleaned.get("barcode"):
            raise forms.ValidationError("품목제조보고번호 또는 바코드 중 하나는 입력해 주세요.")
        return cleaned
