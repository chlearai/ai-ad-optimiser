"""Webcity advertising performance. Meta-reported leads and base spend only."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

INCEPTION = date(2026, 12, 4)
IST = timezone(timedelta(hours=5, minutes=30))


def reporting_ranges(daily_start=None, daily_end=None, cumulative_start=None,
                     cumulative_end=None, today=None):
    today = today or datetime.now(IST).date()
    yesterday = today - timedelta(days=1)
    ranges = []
    for start, end, default_start in (
        (daily_start, daily_end, yesterday),
        (cumulative_start, cumulative_end, INCEPTION),
    ):
        if (start is None) != (end is None):
            raise ValueError('Select both From and To dates.')
        start, end = start or default_start, end or yesterday
        if start < INCEPTION or start > end or end > today:
            raise ValueError('Select dates from 4 December 2026 through today, with From on or before To.')
        ranges.append((start, end))
    return tuple(ranges)


def _number(value):
    result = Decimal(str(value))
    if not result.is_finite() or result < 0:
        raise ValueError('Invalid Meta metric')
    return result


def _money(value):
    return float(value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def build_section(insights, start, end):
    spend, leads = Decimal(0), Decimal(0)
    if insights is not None:
        for insight in insights:
            day = date.fromisoformat(insight['date_start'])
            if not start <= day <= end:
                continue
            spend += _number(insight.get('spend', 0))
            # Meta's aggregate lead action already includes its subtypes.
            # Summing onsite/offsite aliases as well would double count.
            for action in insight.get('actions', []) or []:
                if action.get('action_type') == 'lead':
                    leads += _number(action['value'])
                    break
        if leads != leads.to_integral_value():
            raise ValueError('Unexpected fractional Meta lead count')
    available = insights is not None
    row = {
        'project': 'Webcity',
        'leads': int(leads) if available else None,
        'cpl': _money(spend / leads) if available and leads else None,
        'google_spend': None,
        'meta_spend': _money(spend) if available else None,
        'total_spend': _money(spend) if available else None,
    }
    return {'start': start.isoformat(), 'end': end.isoformat(),
            'rows': [row], 'total': {**row, 'project': 'TOTAL'}}


def fetch_meta_insights(account, start, end):
    """Use only the Webcity record's configured Meta account; propagate failures."""
    from backend.services.connectors import MetaAdsConnector
    from facebook_business.adobjects.adaccount import AdAccount
    external_id = (account.meta_external_id or '').strip()
    if not account.has_meta or not external_id:
        raise ValueError('Connect the Webcity Meta ad account in Manage Client/Brand.')
    connector = MetaAdsConnector(account)
    if not connector.is_valid:
        raise ValueError('Reconnect Meta for Mantri Webcity in Integrations.')
    ad_account = AdAccount(external_id, api=connector.api)
    metadata = dict(ad_account.api_get(fields=['name', 'currency', 'timezone_name']))
    if metadata.get('currency') != 'INR':
        raise ValueError('The connected Meta ad account must report in INR.')
    if metadata.get('timezone_name') not in ('Asia/Kolkata', 'Asia/Calcutta'):
        raise ValueError('The connected Meta ad account must use India time for this report.')
    # No status filter: historical spend from paused or archived campaigns counts too.
    insights = ad_account.get_insights(fields=['spend', 'actions', 'date_start'], params={
        'time_range': {'since': start.isoformat(), 'until': end.isoformat()},
        'time_increment': 1, 'level': 'account',
    })
    return [dict(row) for row in insights], {'id': external_id, 'name': metadata.get('name', '')}
