/** @odoo-module **/
import { FormController } from "@web/views/form/form_controller";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";

const FormControllerPatch = {
    setup() {
        this._super();
        this.rpc = useService("rpc");
        this.notification = useService("notification");
        this.action = useService("action");
        this.loadFiscalPrinterSettings();
    },

    async loadFiscalPrinterSettings() {
        try {
            const settings = await this.rpc("/fiscal_printer/get_config");
            this.fiscalPrinterSettings = {
                apiKey: settings.api_key,
                machineId: settings.machine_id,
                hostAddress: settings.host_address,
            };
            console.debug("[Fiscal Printer] Settings loaded", this.fiscalPrinterSettings);
        } catch (error) {
            console.error("[Fiscal Printer] Failed to load settings", error);
            this.notification.add(
                `Failed to load fiscal printer settings: ${error.message || "Unknown error"}`,
                { type: "danger" }
            );
        }
    },

    async printToPOS() {
        console.log("[Fiscal Printer] Initiating POS print...");
        const invoiceId = this.model.root.resId;

        // Validate configuration
        const { apiKey, hostAddress } = this.fiscalPrinterSettings || {};
        if (!apiKey || !hostAddress) {
            this.notification.add("Fiscal printer configuration is incomplete", {
                type: "danger",
                title: "Configuration Error"
            });
            return;
        }

        // Check for duplicate printing
        if (this.model.root.data.fs_number && this.model.root.data.fs_number !== "N/A") {
            this.notification.add(
                `Invoice already printed with FS Number: ${this.model.root.data.fs_number}`,
                { type: "warning", title: "Already Printed" }
            );
            return;
        }

        try {
            // 1. First get the invoice data with transaction ID
            const data = await this.rpc("/fiscal_printer/get_invoice_data", {
                invoice_id: invoiceId
            });
            if (data.error) throw new Error(data.error);

            const payload = data.payload;
            const transactionId = payload.TransactionID;
            const url = `${hostAddress}/pedsfpsrv/api/SalesInvoice/PrintInvoice`;

            // 2. Send to fiscal printer
            const response = await fetch(`${url}?printCopy=false`, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "ApiKey": apiKey,
                },
                body: JSON.stringify(payload),
                timeout: 10000, // 10 second timeout
            });

            if (!response.ok) {
                throw new Error(`POS responded with status ${response.status}`);
            }

            const result = await response.json();
            console.debug("[Fiscal Printer] POS Response:", result);

            if (result.Success === "true") {
                // 3. Update FS fields with response data
                await this.rpc("/fiscal_printer/update_fs_fields", {
                    invoice_id: invoiceId,
                    response_content: result.Content || {},
                    transaction_id: transactionId,
                });

                // 4. Refresh the form to show updated values
                await this.model.load();

                this.notification.add(
                    result.ShortMessage || "Invoice printed successfully",
                    { type: "success", title: "Print Success" }
                );
            } else {
                throw new Error(result.ShortMessage || "Print failed without error message");
            }
        } catch (error) {
            console.error("[Fiscal Printer] Print error:", error);
            this.notification.add(
                `Print failed: ${error.message}`,
                { type: "danger", title: "Print Error" }
            );

            // Ensure form is refreshed to show any partial updates
            this.model.load();
        }
    },

    async cancelPOS() {
        console.log("[Fiscal Printer] Initiating cancellation...");
        const { apiKey, machineId, hostAddress } = this.fiscalPrinterSettings || {};

        if (!apiKey || !hostAddress || !machineId) {
            this.notification.add("Missing fiscal printer configuration", {
                type: "danger",
                title: "Configuration Error"
            });
            return;
        }

        try {
            const url = `${hostAddress}/pedsfpsrv/api/SalesInvoice/cancelfstransaction`;
            const response = await fetch(`${url}?fpMachineId=${machineId}`, {
                method: "GET",
                headers: { "ApiKey": apiKey },
                timeout: 10000,
            });

            if (!response.ok) {
                throw new Error(`POS responded with status ${response.status}`);
            }

            const result = await response.json();
            console.debug("[Fiscal Printer] Cancel Response:", result);

            this.notification.add(
                result["Cancelation Result Message"] || "Cancellation completed",
                { type: "info", title: "Cancellation Result" }
            );
        } catch (error) {
            console.error("[Fiscal Printer] Cancel error:", error);
            this.notification.add(
                `Cancellation failed: ${error.message}`,
                { type: "danger", title: "Cancellation Error" }
            );
        }
    },

    async getFSInfo() {
        console.log("[Fiscal Printer] Retrieving FS info...");
        const invoiceId = this.model.root.resId;
        const transactionId = this.model.root.data.fs_transaction_id || this.model.root.data.name;
        const { apiKey, hostAddress } = this.fiscalPrinterSettings || {};

        if (!apiKey || !hostAddress) {
            this.notification.add("Missing fiscal printer configuration", {
                type: "danger",
                title: "Configuration Error"
            });
            return;
        }

        try {
            const url = `${hostAddress}/pedsfpsrv/api/SalesInvoice/getinvoiceprintstatus`;
            const payload = {
                ThirdPartyID: "Odoo",
                TenantId: "DefaultTenant",
                TransactionID: transactionId,
            };

            const response = await fetch(url, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "ApiKey": apiKey,
                },
                body: JSON.stringify(payload),
                timeout: 10000,
            });

            if (!response.ok) {
                throw new Error(`POS responded with status ${response.status}`);
            }

            const result = await response.json();
            console.debug("[Fiscal Printer] FS Info Response:", result);

            if (result.Success === "true") {
                await this.rpc("/fiscal_printer/update_fs_fields", {
                    invoice_id: invoiceId,
                    response_content: result.Content || {},
                    transaction_id: transactionId,
                });

                // Refresh the form to show updated values
                await this.model.load();

                const content = result.Content || {};
                const message = [
                    `FS Invoice Number: ${content.FSInvoiceNumber || "N/A"}`,
                    `Machine ID: ${content.FPMachineID || "N/A"}`,
                    `EJ Number: ${content.EJNumber || "N/A"}`,
                    `Timestamp: ${content.TimeStamp || "N/A"}`,
                ].join("\n");

                this.notification.add(message, {
                    title: "Fiscal Status",
                    type: "info",
                    sticky: true,
                });
            } else {
                throw new Error(result.ShortMessage || "Failed to retrieve FS info");
            }
        } catch (error) {
            console.error("[Fiscal Printer] FS Info error:", error);
            this.notification.add(
                `Failed to get FS info: ${error.message}`,
                { type: "danger", title: "FS Info Error" }
            );
        }
    },
};

patch(FormController.prototype, "peds_fs_printing_Integration_client.POS", FormControllerPatch);
console.log("[Fiscal Printer] Controller successfully patched");