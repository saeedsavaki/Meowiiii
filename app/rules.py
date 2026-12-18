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


WITHDRAW_FEE = 250_000


def withdraw_fee_amount(fee_value: str | None = None, amount: int = 0) -> int:
    """The withdrawal fee is FIXED at 250,000 میو پوینت (Saeed,
    2026-12-17: 250,000 everywhere, no other value anywhere).

    Any stored/env/admin value is ignored so an old stored setting
    can never resurface a different fee. The fee comes OUT of the
    requested amount: withdrawing 5,000,000 pays out 4,750,000 and
    credits 250,000 to the owner. Capped at the amount itself.
    """
    return max(0, min(WITHDRAW_FEE, amount))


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
    # EXPLOIT closed 2026-12-18 ~17:09 Tehran (Saeed's screenshots):
    # a player replied «میو بانک» to OUR OWN deposit-guide panel and
    # was charged 5,000,000 for free — the guide itself contains the
    # intermediary account, the words «تراکنش موفقیت آمیز بود» (step
    # 4) and «حداقل واریز 5,000,000 … کمتر از مبلغ…», which this
    # parser read as a successful 5M receipt with no payer. An
    # instruction/guide panel is never a receipt, whatever else it
    # quotes; a real Meowie receipt carries none of these markers.
    if any(k in norm for k in (
            "خزانه | شارژ", "راهنمای واریز", "حداقل واریز",
            "ثبت تراکنش", "کمتر از مبلغ")):
        return None
    # A «تراکنش‌های اخیر» PANEL is not a receipt: reading its first
    # «مبلغ» line here would bypass the per-entry destination check
    # in deposit_transactions_entries (alt-account / incoming first
    # entry credited). Panels go through that parser only.
    squashed = re.sub(r"[\s\u200c]+", "", norm)
    if "تراکنش‌هایاخیر" in squashed or "تراکنشهایاخیر" in squashed:
        return None
    if "📥" in norm:
        return None  # incoming transfer marker — never a deposit
    # Destination must really be the intermediary (audit
    # 2026-12-18, second pass): the account/name appearing only on
    # the SENDER side (مبدا/فرستنده — e.g. a withdrawal payout FROM
    # the intermediary to the player) is not a deposit, and a
    # destination account that is some other number overrides a
    # spoofed «به نام: Mmd mehdi» (anyone can rename themselves).
    dest_accounts, dest_named, source_side = [], False, False
    for line in norm.splitlines():
        runs = [re.sub(r"\D", "", r) for r in
                re.findall(r"(?<![\d,])\d(?:[ -]?\d){7,15}(?![\d,])", line)]
        if "مقصد" in line or "گیرنده" in line:
            dest_accounts += [r for r in runs if 8 <= len(r) <= 16]
            dest_named = dest_named or "Mmd mehdi" in line
        elif "به نام" in line and "Mmd mehdi" in line:
            dest_named = True
        if any(k in line for k in ("مبدا", "فرستنده", "پرداخت‌کننده",
                                   "پرداخت کننده", "از حساب")) and \
                (bank_account_number in re.sub(r"\D", "", line)
                 or "Mmd mehdi" in line):
            source_side = True
    if dest_accounts and bank_account_number not in dest_accounts:
        return None
    if source_side and bank_account_number not in dest_accounts \
            and not dest_named:
        return None
    digits_only = re.sub(r"\D", "", norm)
    if bank_account_number not in digits_only and not (
            "Mmd mehdi" in norm and "کارت به کارت" in norm):
        return None
    if not any(k in norm for k in
               ("موفق", "موفقیت", "انجام شد", "✅")):
        return None
    for line in norm.splitlines():
        # Instruction amounts («حداقل…», «مثال: …») are not transfers.
        if any(k in line for k in ("حداقل", "مثال", "کمتر از")):
            continue
        if ("مبلغ کارت به کارت" in line or "مبلغ واریز" in line
                or ("مبلغ" in line and "کارمزد" not in line
                    and "موجودی" not in line)):
            m = re.search(r"(\d[\d,٬ ]*\d|\d)", line)
            if m:
                amount = int(m.group(1).replace(",", "").replace("٬", "").replace(" ", ""))
                return amount if 0 < amount <= 10**18 else None
    return None


_JALALI_MONTHS = ("فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد",
                  "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند")


def deposit_datetime_text(text: str) -> str | None:
    """Normalized «24 آذر 1405 01:10» (or numeric date + time) in text.

    Saeed, 2026-12-15: the transactions panel shows each transfer's
    date and time, so use them to stop the same transfer being
    credited again from a later panel message.
    """
    norm = text.translate(FA_DIGITS).replace("ي", "ی").replace("ك", "ک")
    months = "|".join(_JALALI_MONTHS)
    m = re.search(
        rf"(\d{{1,2}})\s*({months})\s*(\d{{4}})"
        r"[^\d]{0,12}(\d{1,2}):(\d{2})(?::(\d{2}))?", norm)
    if m:
        sec = f":{int(m.group(6)):02d}" if m.group(6) else ""
        return (f"{int(m.group(1))} {m.group(2)} {m.group(3)} "
                f"{int(m.group(4)):02d}:{m.group(5)}{sec}")
    m = re.search(
        r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})"
        r"[^\d]{0,12}(\d{1,2}):(\d{2})(?::(\d{2}))?", norm)
    if m:
        sec = f":{int(m.group(6)):02d}" if m.group(6) else ""
        return (f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d} "
                f"{int(m.group(4)):02d}:{m.group(5)}{sec}")
    return None


def deposit_transactions_entries(panel_text: str,
                               bank_account_number: str) -> dict | None:
    """Latest intermediary deposit off Meowie's «تراکنش‌های اخیر» panel.

    Returns a list of {amount, occurred_at, source_account}, latest
    first — occurred_at is
    the transfer's own date+time from its block (None when the panel
    text was truncated before it), source_account is the panel
    owner's account from the header. Together with the amount they
    identify one transfer, so reposting the panel later cannot
    credit it twice (Saeed, 2026-12-15).
    """
    norm = panel_text.translate(FA_DIGITS).replace("ي", "ی").replace("ك", "ک")
    # Same 2026-12-18 guide-panel exploit: the deposit guide quotes
    # «تراکنش های اخیر» in its steps — it is not that panel.
    if any(k in norm for k in (
            "خزانه | شارژ", "راهنمای واریز", "حداقل واریز",
            "ثبت تراکنش")):
        return []
    squashed = re.sub(r"[\s\u200c]+", "", norm)
    if "تراکنش‌هایاخیر" not in squashed and "تراکنشهایاخیر" not in squashed:
        return []
    digits_only = re.sub(r"\D", "", norm)
    if bank_account_number not in digits_only and "Mmd mehdi" not in norm:
        return []
    lines = norm.splitlines()
    source_account = None
    for line in lines:
        if "تراکنش" in line and "اخیر" in line:
            break
        if "شماره حساب" in line and "مقصد" not in line:
            m = re.search(r"(\d{8,16})", re.sub(r"[\s-]", "", line))
            if m and m.group(1) != bank_account_number:
                source_account = m.group(1)
                break
    entries = []
    for i, line in enumerate(lines):
        if any(k in line for k in ("سود بانکی", "موجودی", "کارمزد")):
            continue
        if "کارت به کارت" not in line and "کارت‌به‌کارت" not in line:
            continue
        # Block ends at the next entry so a neighbouring transfer's
        # destination/amount/date can never bleed into this one.
        block = []
        for cand in lines[i:i + 8]:
            if block and ("کارت به کارت" in cand
                          or "کارت‌به‌کارت" in cand):
                break
            block.append(cand)
        # SECURITY (audit 2026-12-18): the destination must be the
        # intermediary IN THIS ENTRY. Before, the account only had
        # to appear somewhere in the panel, so a big transfer to
        # the player's own alt account listed above an old small
        # intermediary transfer credited in full for free. An
        # incoming transfer (📥) is not a deposit either.
        block_text = "\n".join(block)
        if "📥" in line:
            continue
        if bank_account_number not in re.sub(r"\D", "", block_text) \
                and "Mmd mehdi" not in block_text:
            continue
        # A shown destination account that is NOT the intermediary
        # overrides the holder name: a player renamed «Mmd mehdi»
        # receiving on their alt account must not credit (the name
        # alone only counts when no destination number is shown).
        dest_runs = []
        for cand in block:
            if "مقصد" in cand or "گیرنده" in cand:
                dest_runs += [re.sub(r"\D", "", r) for r in re.findall(
                    r"(?<![\d,])\d(?:[ -]?\d){7,15}(?![\d,])", cand)]
        dest_runs = [r for r in dest_runs if 8 <= len(r) <= 16]
        if dest_runs and bank_account_number not in dest_runs:
            continue
        amount = None
        # Amount may ride on the same line or a few lines below
        # (real panel: کارت به کارت / مقصد / به نام / مبلغ انتقال یافته).
        for cand in block[:5]:
            if any(k in cand for k in ("سود بانکی", "موجودی", "کارمزد")):
                continue
            for m in re.finditer(r"(\d[\d,٬]{4,}\d|\d{5,})", cand):
                raw = m.group(1).replace(",", "").replace("٬", "")
                if raw == bank_account_number or len(raw) >= 12:
                    continue  # account number, not an amount
                value = int(raw)
                if 0 < value <= 10**18:
                    amount = value
                    break
            if amount is not None:
                break
        if amount is None:
            continue
        entries.append(
            {"amount": amount,
             "occurred_at": deposit_datetime_text("\n".join(block)),
             "source_account": source_account})
    return entries


def deposit_transactions_entry(panel_text: str,
                               bank_account_number: str) -> dict | None:
    """Latest entry only (see deposit_transactions_entries)."""
    entries = deposit_transactions_entries(panel_text, bank_account_number)
    return entries[0] if entries else None


def deposit_transactions_amount(panel_text: str,
                                bank_account_number: str) -> int | None:
    """Latest intermediary deposit amount (see deposit_transactions_entry)."""
    entry = deposit_transactions_entry(panel_text, bank_account_number)
    return entry["amount"] if entry else None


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
