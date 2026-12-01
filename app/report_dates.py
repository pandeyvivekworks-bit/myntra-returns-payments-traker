"""Read-only reporting window. Never alters reconciliation or eligibility."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

DATE_FIELDS={'daily':'date','batches':'date','imports':'created','pod':'date','returns':'return_created','cancelled':'cancel_date','payment_transactions':'date','settlements':'date','claims':'anchor','alerts':'alert_date','followups':'followup_date','deductions':'deduction_date','exceptions':'source_date','sku_costs':'source_date'}

def report_field(view): return DATE_FIELDS.get(view,'order_date')
def iso_day(value):
    if not value:return ''
    try:
        if 'T' in str(value) or ' ' in str(value):
            dt=datetime.fromisoformat(str(value).replace('Z','+00:00'))
            return (dt.astimezone(ZoneInfo('Asia/Kolkata')) if dt.tzinfo else dt).date().isoformat()
        return date.fromisoformat(str(value)[:10]).isoformat()
    except (TypeError,ValueError):return ''
def valid_window(start,end):
    return all(not v or (len(v)==10 and iso_day(v)==v) for v in (start,end)) and (not start or not end or start<=end)
def in_window(row,field,start='',end=''):
    if not start and not end:return True
    d=iso_day(row.get(field))
    return bool(d and (not start or d>=start) and (not end or d<=end))
def status_style(value):
    s=str(value or '').lower()
    if not s or s in ('—','none'):return None
    if any(x in s for x in ('expired','mismatch','differs','shortfall','rejected','lost','not matched','no payment evidence','cannot file','unmatched','conflict','failed','deadline passed')):return ('FCE4E4','9F2020')
    if any(x in s for x in ('pending','waiting','not bank verified','review','missing','partial','outside','urgent','not supplied','unverified','not received','ambiguous','claim window','zero net','too early')):return ('FFF1CB','805000')
    if s in ('rto','customer return','rtn','rts','return'):return ('EDE6FA','634597')
    if 'cancel' in s:return ('E8E9EB','494D52')
    if any(x in s for x in ('confirmed','matched','received','delivered','approved','completed','saved','paid')):return ('DCF4E4','176238')
    if 'transit' in s or 'dispatch' in s or 'filed' in s:return ('DFE9FB','244982')
    return None
