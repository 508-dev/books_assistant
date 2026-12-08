// Bills are paid with Pay what we owe. For everyone who can't pay by hand (Automation Settings), ERPNext's own
// Create → Payment opens it for this bill, and "Is Paid" (paying on the bill itself) is hidden.
frappe.provide("books_assistant");

books_assistant.payments_by_hand = function () {
	const gate = frappe.boot.books_assistant_payment_gate || {};
	return !gate.mode || gate.mode === "Off" || gate.can_pay_by_hand;
};

frappe.ui.form.on("Purchase Invoice", {
	refresh(frm) {
		if (books_assistant.payments_by_hand()) return;
		if (frm.cscript) {
			frm.cscript.make_payment_entry = () => books_assistant.pay_supplier(frm.doc.supplier, [frm.doc.name]);
		}
		if (!frm.doc.is_paid) frm.toggle_display("is_paid", false);
	},
});
