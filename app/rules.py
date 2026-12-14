"""Pure money/command rules — no Telegram, DB or env imports.

Kept dependency-free so tests/test_core.py can verify the money math
with plain ``python -m unittest`` (Saeed, 2026-12-14: automated tests
so a future change cannot silently break payout/fee amounts).
"""
from __future__ import annotations

import re

FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def payout_split(pot: int, commission_percent: int,
                 winner_count: int) -> tuple[int, int]:
    """(amount_each_winner, commission_to_owner) for a finished pot.

    Commission is ``commission_percent`` of the pot; winners split the
    rest equally. The indivisible remainder (a few coins at most) goes
    to the owner with the commission instead of vanishing, so
    ``amount_each * winner_count + commission == pot`` always.
    """
    if winner_count < 1:
        raise ValueError("winner_count must be >= 1")
    commission = pot * commission_percent // 100
    payout = pot - commission
    amount_each = payout // winner_count
    commission += payout - amount_each * winner_count
    return amount_each, commission


def transfer_fee(amount: int, fee_percent: int) -> int:
    """Transfer fee charged ON TOP to the sender, rounded UP.

    Never 0 while a fee percent is set (Saeed, 2026-12-12): a
    1-coin transfer still pays a 1-coin fee.
    """
    if fee_percent <= 0:
        return 0
    return max(1, -(-amount * fee_percent // 100))


def withdraw_fee_amount(fee_value: str | None, amount: int) -> int:
    """Parse the stored withdrawal fee ("200000" or "1%") to coins.

    The fee comes OUT of the requested amount: withdrawing 5,000,000
    at the fixed 200,000 fee pays out 4,800,000 and credits 200,000
    to the owner. Capped at the amount itself; unparsable/empty = 0.
    """
    if not fee_value:
        return 0
    value = str(fee_value).strip().translate(FA_DIGITS).replace(",", "")
    try:
        if value.endswith("%"):
            fee = amount * int(value[:-1].strip()) // 100
        else:
            fee = int(value)
    except ValueError:
        return 0
    return max(0, min(fee, amount))


def is_table_command(text: str) -> bool:
    """True only for «قمار»/«کازینو» alone or followed by one argument.

    «قمارباز» / «کازینویی» are ordinary words, not commands
    (Saeed, 2026-12-14) — a bare startswith() used to open the menu
    for them.
    """
    parts = text.strip().split()
    return bool(parts) and parts[0] in ("قمار", "کازینو") and len(parts) <= 2


def deposit_receipt_amount(panel_text: str, bank_account_number: str) -> int | None:
    """Read the deposit amount off a Meowie card-to-card receipt.

    A valid receipt must show the intermediary account as the
    destination, a successful-transfer line, and the
    «مبلغ کارت به کارت» amount. Anything else returns None.
    """
    norm = panel_text.translate(FA_DIGITS)
    digits_only = re.sub(r"\D", "", norm)
    if bank_account_number not in digits_only and not (
            "Mmd mehdi" in norm and "کارت به کارت" in norm):
        return None
    if not any(k in norm for k in
               ("موفق", "موفقیت", "انجام شد", "✅")):
        return None
    for line in norm.splitlines():
        if ("مبلغ کارت به کارت" in line or "مبلغ واریز" in line
                or ("مبلغ" in line and "کارمزد" not in line
                    and "موجودی" not in line)):
            m = re.search(r"(\d[\d,٬ ]*\d|\d)", line)
            if m:
                amount = int(m.group(1).replace(",", "").replace("٬", "").replace(" ", ""))
                return amount if 0 < amount <= 10**18 else None
    return None


def deposit_transactions_amount(panel_text: str,
                                bank_account_number: str) -> int | None:
    """Latest intermediary deposit off Meowie's «تراکنش‌های اخیر» panel.

    Saeed, 2026-12-15 ~00:47 Tehran: deposit crediting must be
    automatic and fast — the manual «ثبت تراکنش 8m» + owner approval
    annoys players. Bots cannot see each other's messages, so the
    fastest safe trigger is ONE short reply to this (unedited) panel;
    the bot reads the amount itself and credits instantly, no amount
    typed, no approval. The panel must name the intermediary account
    (or its holder) so a card-to-card to somebody else cannot be
    claimed as a casino deposit. Interest/balance/fee lines are
    skipped; the first (latest) card-to-card amount wins.
    """
    norm = panel_text.translate(FA_DIGITS).replace("ي", "ی").replace("ك", "ک")
    squashed = re.sub(r"[\s\u200c]+", "", norm)
    if "تراکنش‌هایاخیر" not in squashed and "تراکنشهایاخیر" not in squashed:
        return None
    digits_only = re.sub(r"\D", "", norm)
    if bank_account_number not in digits_only and "Mmd mehdi" not in norm:
        return None
    lines = norm.splitlines()
    for i, line in enumerate(lines):
        if any(k in line for k in ("سود بانکی", "موجودی", "کارمزد")):
            continue
        if "کارت به کارت" not in line and "کارت‌به‌کارت" not in line:
            continue
        # Amount may ride on the same line or a few lines below
        # (real panel: کارت به کارت / مقصد / به نام / مبلغ انتقال یافته).
        for cand in lines[i:i + 5]:
            if any(k in cand for k in ("سود بانکی", "موجودی", "کارمزد")):
                continue
            for m in re.finditer(r"(\d[\d,٬]{4,}\d|\d{5,})", cand):
                raw = m.group(1).replace(",", "").replace("٬", "")
                if raw == bank_account_number or len(raw) >= 12:
                    continue  # account number, not an amount
                amount = int(raw)
                if 0 < amount <= 10**18:
                    return amount
    return None


# Labels a Meowie receipt may use for the payer (source) side. The
# destination/intermediary side is deliberately NOT in these lists.
_PAYER_ACCOUNT_LABELS = ("مبدا", "فرستنده", "پرداخت‌کننده", "پرداخت کننده",
                         "واریزکننده", "واریز کننده", "از حساب", "از کارت")
_PAYER_NAME_LABELS = ("نام فرستنده", "نام پرداخت", "نام واریز",
                      "پرداخت‌کننده", "پرداخت کننده", "واریزکننده",
                      "واریز کننده", "صاحب حساب مبدا", "فرستنده")


def deposit_receipt_payer(panel_text: str,
                          bank_account_number: str) -> dict:
    """Identifiable payer fields on a Meowie receipt, if it shows any.

    Returns a dict with any of: ``account`` (source account digits),
    ``username`` (@handle, without @), ``telegram_id`` (int, only
    when explicitly labelled آیدی/شناسه), ``name`` (payer name).
    Empty dict = the receipt carries no payer identity we can check
    (the known limitation: then only reply-to-receipt + one claim
    per receipt guard the claim). The intermediary destination
    account is never reported as the payer account.
    """
    norm = panel_text.translate(FA_DIGITS)
    out: dict = {}
    for line in norm.splitlines():
        low = line.strip()
        if "account" not in out and any(k in low for k in _PAYER_ACCOUNT_LABELS):
            for run in re.findall(r"(?<![\d,])\d(?:[ -]?\d){7,15}(?![\d,])", low):
                digits = re.sub(r"\D", "", run)
                if 8 <= len(digits) <= 16 and digits != bank_account_number:
                    out["account"] = digits
                    break
        if "name" not in out and any(k in low for k in _PAYER_NAME_LABELS):
            # Value after the label's ':' / '：', minus any digits-only
            # account number riding on the same line.
            value = re.split(r"[:：]", low, maxsplit=1)[-1].strip()
            value = re.sub(r"[\d,٬ -]{8,}", "", value).strip(" -|")
            if value and not value.replace(" ", "").isdigit():
                out["name"] = value
        if "telegram_id" not in out and ("آیدی" in low or "شناسه" in low):
            m = re.search(r"(\d{5,15})", low)
            if m:
                out["telegram_id"] = int(m.group(1))
    m = re.search(r"@([A-Za-z][A-Za-z0-9_]{3,31})", norm)
    if m:
        out["username"] = m.group(1)
    return out
