from odoo import _, fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    credit_card_documents_folder_id = fields.Many2one(
        "documents.document", string="Credit card statements folder",
        domain="[('type', '=', 'folder')]",
        help="Documents folder of the card statements. Created automatically.",
    )

    def _credit_card_documents_root(self):
        """Root folder of the card statements, created on first use.

        The statement PDFs list the purchases of every cardholder, so the
        folder is closed to internal users and its members are the credit
        card users (D-T22).
        """
        self.ensure_one()
        folder = self.credit_card_documents_folder_id
        if folder and folder.active:
            return folder
        lang = self.partner_id.lang or self.env.lang
        folder = self.env["documents.document"].sudo().with_context(lang=lang).create({
            "name": _("Credit cards"),
            "type": "folder",
            "company_id": self.id,
            "owner_id": False,
            "access_internal": "none",
            "access_via_link": "none",
            "is_access_via_link_hidden": True,
        })
        self.sudo().credit_card_documents_folder_id = folder
        self._credit_card_sync_documents_access()
        return folder

    def _credit_card_documents_members(self):
        """Partners allowed in the folder and their role."""
        self.ensure_one()
        user_group = self.env.ref("credit_card_management.group_credit_card_user")
        manager_group = self.env.ref("credit_card_management.group_credit_card_manager")
        users = user_group.sudo().all_user_ids.filtered(
            lambda u: u.active and not u.share and self in u.company_ids
        )
        return {
            user.partner_id: ("edit" if manager_group in user.all_group_ids else "view")
            for user in users
        }

    def _credit_card_sync_documents_access(self):
        """Make the folder members match the credit card users; propagated to its content."""
        for company in self:
            folder = company.sudo().credit_card_documents_folder_id
            if not folder:
                continue
            wanted = company._credit_card_documents_members()
            current = {access.partner_id: access.role for access in folder.access_ids if access.partner_id and access.role}
            changes = {partner: (role, False) for partner, role in wanted.items() if current.get(partner) != role}
            changes.update({partner: (False, False) for partner in current if partner not in wanted})
            # Groups shared by hand would open the statements to other users.
            groups = {access.group_id: (False, False) for access in folder.access_ids if access.group_id}
            if changes or groups or folder.access_internal != "none":
                folder.action_update_access_rights(
                    access_internal="none", access_via_link="none", partners=changes, groups=groups,
                )
