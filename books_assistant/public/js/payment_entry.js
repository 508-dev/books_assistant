// On a draft payment to a supplier, say before any money is sent if the client hasn't paid for the bills yet.
// (erp_rules says the same when the payment is submitted, which is after the bank transfer.)
frappe.provide("books_assistant");

// A payment started by hand (not from Pay what we owe or Bank Review) won't save for most people; say so up front.
books_assistant.gate_notice = function (frm) {
	const gate = frappe.boot.books_assistant_payment_gate || {};
	if (frm.doc.docstatus !== 0 || frm.doc.books_assistant_source || frm.doc.amended_from) return "";
	if (!gate.mode || gate.mode === "Off" || gate.can_pay_by_hand) return "";
	const verb = gate.mode === "Block" ? __("won't save") : __("is discouraged");
	return __(
		"A payment started here {0}. Pay people with <b>Pay what we owe</b> (the <a href='/app/start-here'>Start Here</a> page, or Create → Payment on a bill), and record money that has arrived from <a href='/app/bank-review'>Bank Review</a>.",
		[verb]
	);
};

books_assistant.show_fronting = frappe.utils.debounce(function (frm) {
	const refs = (frm.doc.references || []).filter((r) => r.reference_doctype === "Purchase Invoice" && r.reference_name);
	const notice = books_assistant.gate_notice(frm);
	if (frm.doc.docstatus !== 0 || frm.doc.payment_type !== "Pay" || !refs.length) {
		frm.set_intro(notice, "orange");
		return;
	}
	frappe
		.call({
			method: "books_assistant.pay_supplier.payment_warnings",
			args: { references: refs.map((r) => ({ reference_doctype: r.reference_doctype, reference_name: r.reference_name })) },
		})
		.then(({ message }) => {
			const parts = notice ? [notice] : [];
			if (message && message.length) {
				parts.push(
					`<b>${__("Before you send this money:")}</b><br>` +
						message.map((m) => frappe.utils.escape_html(m)).join("<br><br>")
				);
			}
			frm.set_intro(parts.join("<br><br>"), "orange");
		});
}, 300);

// ERPNext fills Company Bank Account with the company default (Chase) even when the money moves through
// another bank. Keep it in line with the bank account the payment actually uses.
books_assistant.sync_company_bank = function (frm) {
	if (frm.doc.docstatus !== 0) return;
	const gl = frm.doc.payment_type === "Receive" ? frm.doc.paid_to : frm.doc.paid_from;
	if (!gl) return;
	frappe.db.get_value("Bank Account", { account: gl, is_company_account: 1 }, "name").then(({ message }) => {
		const name = message && message.name;
		if (name && name !== frm.doc.bank_account) frm.set_value("bank_account", name);
	});
};

frappe.ui.form.on("Payment Entry", {
	refresh(frm) {
		books_assistant.show_fronting(frm);
		if (frm.is_new()) books_assistant.sync_company_bank(frm);
	},
	paid_from: (frm) => books_assistant.sync_company_bank(frm),
	paid_to: (frm) => books_assistant.sync_company_bank(frm),
	references_remove: (frm) => books_assistant.show_fronting(frm),
});

frappe.ui.form.on("Payment Entry Reference", {
	reference_name: (frm) => books_assistant.show_fronting(frm),
});
