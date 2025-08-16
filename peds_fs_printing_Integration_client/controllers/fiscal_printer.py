from odoo import http, _
from odoo.http import request
from odoo.exceptions import UserError, ValidationError
import logging
import json

_logger = logging.getLogger(__name__)


class FiscalPrinterController(http.Controller):
    """Enhanced fiscal printer controller with better error handling and security"""

    @http.route('/fiscal_printer/get_config', type='json', auth='user')
    def get_config(self):
        """Get fiscal printer configuration with proper error handling"""
        try:
            if not request.env.user.has_group('account.group_account_user'):
                raise UserError(_("You don't have access to fiscal printer settings"))

            get_param = request.env['ir.config_parameter'].sudo().get_param
            config = {
                'api_key': get_param('fiscal_printer.api_key', default=''),
                'machine_id': get_param('fiscal_printer.machine_id', default=''),
                'host_address': get_param('fiscal_printer.host_address', default=''),
            }

            if not all(config.values()):
                _logger.warning("Incomplete fiscal printer configuration")

            return config

        except Exception as e:
            _logger.error("Failed to get fiscal printer config: %s", str(e))
            return {'error': str(e)}

    @http.route('/fiscal_printer/get_invoice_data', type='json', auth='user')
    def get_invoice_data(self, invoice_id):
        """Get invoice data for fiscal printing with validation"""
        try:
            invoice = request.env['account.move'].browse(int(invoice_id)).sudo()
            if not invoice.exists():
                raise ValidationError(_("Invoice not found"))

            if not invoice.is_invoice():
                raise ValidationError(_("Only invoices can be printed"))

            return {
                'success': True,
                'payload': invoice._prepare_invoice_payload(),
            }

        except Exception as e:
            _logger.error("Failed to get invoice data for ID %s: %s", invoice_id, str(e))
            return {'error': str(e)}

    @http.route('/fiscal_printer/update_fs_fields', type='json', auth='user')
    def update_fs_fields(self, invoice_id, response_content, transaction_id):
        """Update fiscal fields with transaction validation"""
        try:
            invoice = request.env['account.move'].browse(int(invoice_id))
            if not invoice.exists():
                raise ValidationError(_("Invoice not found"))

            if not isinstance(response_content, dict):
                raise ValidationError(_("Invalid response content"))

            invoice._update_fs_fields(response_content, transaction_id)
            return {'success': True}

        except Exception as e:
            _logger.error("Failed to update FS fields for invoice %s: %s", invoice_id, str(e))
            return {'error': str(e)}

    @http.route('/fiscal_printer/set_transaction_id', type='json', auth='user')
    def set_transaction_id(self, invoice_id, transaction_id):
        """Set transaction ID with validation"""
        try:
            if not transaction_id or not isinstance(transaction_id, str):
                raise ValidationError(_("Invalid transaction ID"))

            invoice = request.env['account.move'].browse(int(invoice_id))
            if invoice.exists():
                invoice.write({'fs_transaction_id': transaction_id})
                return {'success': True}
            return {'error': _("Invoice not found")}

        except Exception as e:
            _logger.error("Failed to set transaction ID for invoice %s: %s", invoice_id, str(e))
            return {'error': str(e)}

    @http.route('/fiscal_printer/increment_sequence', type='json', auth='user')
    def increment_sequence(self):
        """Increment transaction sequence with error handling"""
        try:
            sequence = request.env['ir.sequence'].search([
                ('code', '=', 'account.move.fs.transaction')
            ], limit=1)

            if not sequence:
                sequence = request.env['ir.sequence'].create({
                    'name': 'FS Transaction Sequence',
                    'code': 'account.move.fs.transaction',
                    'prefix': 'FST',
                    'padding': 6,
                    'company_id': request.env.company.id,
                })
                _logger.info("Created new fiscal transaction sequence")

            next_val = sequence.next_by_id()
            _logger.debug("Incremented fiscal sequence to: %s", next_val)
            return {'success': True, 'next_value': next_val}

        except Exception as e:
            _logger.error("Failed to increment fiscal sequence: %s", str(e))
            return {'error': str(e)}