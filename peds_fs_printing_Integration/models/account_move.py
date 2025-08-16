from odoo import models, fields, api, _
from odoo.exceptions import UserError
import logging
import requests

_logger = logging.getLogger(__name__)


class AccountMove(models.Model):
    _inherit = 'account.move'

    # Fiscal Fields
    fs_number = fields.Char(string='FS Number', readonly=True)
    fs_timestamp = fields.Datetime(string='Timestamp', readonly=True)
    fs_current_user = fields.Char(string='Current User', readonly=True)
    fs_customer_name = fields.Char(string='Customer Name', readonly=True)
    fs_machine_id = fields.Char(string='Machine ID', readonly=True)
    fs_ej_number = fields.Char(string='EJ Number', readonly=True)
    fs_transaction_id = fields.Char(string='FS Transaction ID', readonly=True)

    @api.model
    def _get_transaction_sequence(self):
        """Get or create the transaction sequence."""
        sequence = self.env['ir.sequence'].search([
            ('code', '=', 'account.move.fs.transaction')
        ], limit=1)

        if not sequence:
            sequence = self.env['ir.sequence'].create({
                'name': 'FS Transaction Sequence',
                'code': 'account.move.fs.transaction',
                'prefix': 'FST',
                'padding': 6,
                'company_id': self.env.company.id,
            })
        return sequence

    def _get_next_transaction_id(self):
        """Get the next transaction ID and immediately reserve it."""
        return self._get_transaction_sequence().next_by_id()

    def _get_pos_config(self):
        """Get POS configuration from system parameters."""
        config = self.env['ir.config_parameter'].sudo()
        return {
            'host': config.get_param('fiscal_printer.host_address'),
            'api_key': config.get_param('fiscal_printer.api_key'),
            'machine_id': config.get_param('fiscal_printer.machine_id'),
        }

    def _prepare_invoice_payload(self):
        """Prepare JSON payload for printing."""
        self.ensure_one()

        if not self.fs_transaction_id:
            self.fs_transaction_id = self._get_next_transaction_id()
            self.env.cr.commit()

        payment_type = "Cash" if (
                not self.invoice_payment_term_id or
                (self.invoice_date_due and self.invoice_date_due == self.invoice_date)
        ) else "Credit"

        return {
            "TenantId": "LH Investment 1",
            "ThirdPartyID": "Odoo",
            "TransactionID": self.fs_transaction_id,
            "ReferenceNumber": self.name,
            "PaymentType": payment_type,
            "PaidVia": payment_type,
            "PaymentReferenceNumber": self.payment_reference or self.name,
            "BuyerName": self.partner_id.name or "Unknown",
            "BuyerTaxIdNumber": self.partner_id.vat or "",
            "UserName": self.env.user.name,
            "TimeStamp": fields.Datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            "LineItem": [
                {
                    "ItemTransactionId": str(line.id),
                    "LineIndex": str(index + 1),
                    "ItemID": line.product_id.default_code or f"PROD{line.id}",
                    "ItemShortName": line.product_id.name or line.name,
                    "ItemDescription": line.name,
                    "UnitName": line.product_uom_id.name or "Unit",
                    "Quantity": line.quantity,
                    "UnitPrice": line.price_unit,
                    "TaxRate": line.tax_ids[0].amount if line.tax_ids else 0,
                } for index, line in enumerate(self.invoice_line_ids)
            ]
        }

    def _update_fs_fields(self, response_data):
        """Update fiscal fields from response data."""
        self.ensure_one()
        if not response_data:
            raise UserError(_("No response data received"))

        self.write({
            'fs_number': response_data.get('FSInvoiceNumber', 'N/A'),
            'fs_timestamp': response_data.get('TimeStamp', fields.Datetime.now()),
            'fs_current_user': self.env.user.name,
            'fs_customer_name': self.partner_id.name or "Unknown",
            'fs_machine_id': response_data.get('FPMachineID', 'N/A'),
            'fs_ej_number': response_data.get('EJNumber', 'N/A'),
        })

    def action_print_to_pos(self):
        """Handle the Print to POS action."""
        self.ensure_one()

        if self.fs_number and self.fs_number != 'N/A':
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _('Already Printed'),
                    'message': _('This invoice was already printed with FS Number: %s') % self.fs_number,
                    'type': 'warning',
                }
            }

        return {
            'type': 'ir.actions.client',
            'tag': 'fiscal_printer_print',
            'params': {'invoice_id': self.id}
        }

    def action_cancel_fiscal(self):
        """Handle the Cancel Fiscal action."""
        self.ensure_one()
        return {
            'type': 'ir.actions.client',
            'tag': 'fiscal_printer_cancel',
            'params': {
                'invoice_id': self.id,
                'transaction_id': self.fs_transaction_id or self.name
            }
        }

    def action_get_fs_info(self):
        """Handle the Get FS Info action."""
        self.ensure_one()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Fiscal Information'),
                'message': _(
                    'FS Number: %s\n'
                    'Transaction ID: %s\n'
                    'Machine ID: %s\n'
                    'EJ Number: %s\n'
                    'Timestamp: %s\n'
                    'Printed By: %s'
                ) % (
                               self.fs_number or 'N/A',
                               self.fs_transaction_id or self.name,
                               self.fs_machine_id or 'N/A',
                               self.fs_ej_number or 'N/A',
                               self.fs_timestamp or 'N/A',
                               self.fs_current_user or 'N/A'
                           ),
                'type': 'info',
                'sticky': True
            }
        }