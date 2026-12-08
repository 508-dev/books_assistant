"""Payments only through the co-op's own tools.

New payments, and journal entries that move money in or out of a bank, must come from Pay what we owe or Bank Review,
which tag what they create. Anything else is stopped (or, in Warn mode, saved with a warning) unless the person is
on the exempt list in Automation Settings. Administrator (scripts, migrations) is always exempt.

Also covered: a Purchase Invoice with "Is Paid" ticked, which pays a bill without any payment at all.
Not covered: amendments (a corrected copy of an existing payment), changes ERPNext makes to submitted documents,
and journal entries that don't touch a bank or cash account (accruals, corrections, write-offs).
"""

from contextlib import contextmanager

import frappe
from frappe import _

SOURCE_FIELD = "books_assistant_source"
PAY_WHAT_WE_OWE = "Pay what we owe"
BANK_REVIEW = "Bank Review"
OFF, WARN, BLOCK = "Off", "Warn", "Block"


@contextmanager
def allow(source):
    """Mark payments and journals created inside this block as coming from one of our tools."""
    previous = frappe.flags.get("books_assistant_source")
    frappe.flags.books_assistant_source = source
    try:
        yield
    finally:
        frappe.flags.books_assistant_source = previous


def mode():
    return frappe.db.get_single_value("Automation Settings", "payment_gate") or OFF


def exempt_users():
    return frappe.get_all("Payment Gate Exemption", filters={"parent": "Automation Settings"}, pluck="user")


def is_exempt(user=None):
    user = user or frappe.session.user
    return user == "Administrator" or user in exempt_users()


def _system_action():
    f = frappe.flags
    return bool(f.in_install or f.in_migrate or f.in_patch or f.in_import or f.in_setup_wizard)


def _check(doc, what):
    """Stop or warn about a document that pays or moves money outside the tools."""
    if _system_action() or doc.get("amended_from"):
        return
    source = frappe.flags.get("books_assistant_source")
    if source and doc.meta.has_field(SOURCE_FIELD):
        doc.set(SOURCE_FIELD, source)  # record which tool made it
    if source or doc.get(SOURCE_FIELD):
        return
    current = mode()
    if current == OFF or is_exempt():
        return
    names = [frappe.utils.get_fullname(u) for u in exempt_users()]
    ask = _("Ask {0} if you need something else.").format(_(" or ").join(names)) if names else ""
    message = what + " " + ask
    if current == BLOCK:
        frappe.throw(message, title=_("Use the payment tools"))
    frappe.msgprint(message, title=_("Please use the payment tools"), indicator="orange")


PAYMENT_MESSAGE = _(
    "Payments are made with <b>Pay what we owe</b> (the Start Here page, a supplier's Create menu, or Create → "
    "Payment on a bill), and money that has arrived is recorded from <b>Bank Review</b>."
)


def check_payment(doc, method=None):
    _check(doc, PAYMENT_MESSAGE)


def check_journal(doc, method=None):
    accounts = {row.account for row in doc.get("accounts") or [] if row.account}
    if not accounts:
        return
    money = frappe.get_all("Account", filters={"name": ["in", list(accounts)], "account_type": ["in", ["Bank", "Cash"]]},
                           pluck="name")
    if money:
        _check(doc, _("Money moving in or out of a bank account is recorded from <b>Bank Review</b> (its matches, "
                      "rules and transfers), and payments are made with <b>Pay what we owe</b>."))


def check_paid_bill(doc, method=None):
    if doc.get("is_paid") and not doc.get("is_return"):
        _check(doc, _("A bill can't be marked as paid on the bill itself. Submit it unpaid, then pay it with "
                      "<b>Pay what we owe</b>."))


def boot(bootinfo):
    """Tell the desk whether this person can still pay by hand, so the forms can point them to the tools."""
    try:
        bootinfo.books_assistant_payment_gate = {"mode": mode(), "can_pay_by_hand": is_exempt()}
    except Exception:
        bootinfo.books_assistant_payment_gate = {"mode": OFF, "can_pay_by_hand": True}
