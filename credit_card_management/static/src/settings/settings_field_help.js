import { patch } from "@web/core/utils/patch";
import { FormLabelHighlightText } from "@web/webclient/settings_form_view/highlight_text/form_label_highlight_text";

// Settings forms use their own label (search highlight) without the "?" of
// the field help. Show it again, only on the credit card settings form: the
// other apps' settings stay as they are.
patch(FormLabelHighlightText.prototype, {
    get showCreditCardFieldHelp() {
        return this.props.record.resModel === "credit.card.settings" && Boolean(this.tooltipHelp);
    },
});
