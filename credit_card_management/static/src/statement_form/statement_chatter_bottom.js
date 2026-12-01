import { patch } from "@web/core/utils/patch";
import { FormRenderer } from "@web/views/form/form_renderer";

// On wide screens Odoo puts the chatter beside the form, which narrows the
// transactions grid of a statement. Keep it below the grid on the statement
// form only (user's request); every other form keeps Odoo's layout.
const SIDE_TO_BOTTOM = {
    SIDE_CHATTER: "BOTTOM_CHATTER",
    EXTERNAL_COMBO_XXL: "EXTERNAL_COMBO",
};

patch(FormRenderer.prototype, {
    mailLayout(hasAttachmentContainer) {
        const layout = super.mailLayout(hasAttachmentContainer);
        if (this.props.record.resModel === "credit.card.statement" && layout in SIDE_TO_BOTTOM) {
            return SIDE_TO_BOTTOM[layout];
        }
        return layout;
    },
});
