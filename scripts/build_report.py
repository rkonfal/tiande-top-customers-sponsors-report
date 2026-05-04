#!/usr/bin/env python3
import csv
import json
import os
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parent
REPORTING = WORKSPACE / 'reporting-v2'
ENV_PATH = REPORTING / '.env.local'
TOP_CUSTOMERS_PATH = REPORTING / 'data/current/top_50_customers_last_year.json'
OUT_DATA = ROOT / 'data'
NOW = datetime.now().astimezone()
LAST30 = NOW - timedelta(days=30)


def load_env(path: Path):
    for raw in path.read_text(encoding='utf-8', errors='ignore').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip())


def wpj_query(query: str, variables: dict):
    req = Request(
        os.environ['WPJ_GRAPHQL_URL'],
        data=json.dumps({'query': query, 'variables': variables}).encode(),
        headers={
            'Content-Type': 'application/json',
            'X-Access-Token': os.environ['WPJ_ACCESS_TOKEN'],
        },
    )
    with urlopen(req, timeout=120) as response:
        payload = json.load(response)
    if payload.get('errors'):
        raise RuntimeError(payload['errors'])
    return payload['data']


def fetch_all_users():
    query = '''
    query($offset:Int,$limit:Int){
      users(offset:$offset, limit:$limit) {
        items {
          id
          email
          name
          surname
          dateRegistered
          data { tiandeID sponsorID tiandeRegDate }
        }
        hasNextPage
      }
    }
    '''
    rows = []
    offset = 0
    limit = 500
    while True:
      data = wpj_query(query, {'offset': offset, 'limit': limit})['users']
      items = data.get('items') or []
      rows.extend(items)
      if not data.get('hasNextPage') or not items:
        break
      offset += limit
    return rows


def build_sponsor_rankings(users):
    by_tiande_id = {}
    for user in users:
        tiande_id = ((user.get('data') or {}).get('tiandeID') or '').strip()
        if tiande_id:
            by_tiande_id[tiande_id] = user

    agg = defaultdict(lambda: {
        'sponsorID': '',
        'sponsorName': '',
        'sponsorEmail': '',
        'sponsorTiandeID': '',
        'registrationsAllTime': 0,
        'registrationsLast30d': 0,
        'lastRegistrationAt': None,
        'sampleRegistrants': []
    })

    for user in users:
        data = user.get('data') or {}
        sponsor_id = (data.get('sponsorID') or '').strip()
        registered_raw = user.get('dateRegistered')
        if not sponsor_id or not registered_raw:
            continue
        try:
            registered_at = datetime.fromisoformat(registered_raw)
        except ValueError:
            continue

        sponsor_user = by_tiande_id.get(sponsor_id)
        name = format_user_name(sponsor_user) if sponsor_user else sponsor_id
        email = sponsor_user.get('email', '') if sponsor_user else ''

        row = agg[sponsor_id]
        row['sponsorID'] = sponsor_id
        row['sponsorName'] = name
        row['sponsorEmail'] = email
        row['sponsorTiandeID'] = sponsor_id
        row['registrationsAllTime'] += 1
        if registered_at >= LAST30:
            row['registrationsLast30d'] += 1
        if row['lastRegistrationAt'] is None or registered_at > datetime.fromisoformat(row['lastRegistrationAt']):
            row['lastRegistrationAt'] = registered_at.isoformat()
        if len(row['sampleRegistrants']) < 5:
            row['sampleRegistrants'].append({
                'name': format_user_name(user),
                'email': user.get('email', ''),
                'registeredAt': registered_at.isoformat()
            })

    all_time = sorted(agg.values(), key=lambda x: (-x['registrationsAllTime'], -(x['registrationsLast30d']), x['sponsorName']))[:50]
    recent = [row for row in agg.values() if row['registrationsLast30d'] > 0]
    recent = sorted(recent, key=lambda x: (-x['registrationsLast30d'], -x['registrationsAllTime'], x['sponsorName']))[:50]

    for idx, row in enumerate(all_time, start=1):
        row['rankAllTime'] = idx
    for idx, row in enumerate(recent, start=1):
        row['rankLast30d'] = idx

    return all_time, recent


def format_user_name(user):
    if not user:
        return ''
    name = (user.get('name') or '').strip()
    surname = (user.get('surname') or '').strip()
    full = ' '.join(part for part in [name, surname] if part).strip()
    return full or user.get('email', '') or 'Unknown'


def write_csv(path: Path, rows, columns):
    with path.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            flat = dict(row)
            if 'sampleRegistrants' in flat:
                flat['sampleRegistrants'] = '; '.join(f"{item['name']} ({item['registeredAt'][:10]})" for item in flat['sampleRegistrants'])
            writer.writerow({key: flat.get(key, '') for key in columns})


def build_html(payload):
    generated = payload['generatedAt']
    customer_rows = ''.join(
        f"<tr><td>{row['rank']}</td><td>{escape(row['label'])}</td><td>{escape(row['email'])}</td><td>{row['orders']}</td><td>{format_money(row['revenueWithVat'])}</td><td>{escape(row['lastOrderAt'][:10])}</td></tr>"
        for row in payload['topCustomers']
    )
    sponsor_all_rows = ''.join(
        f"<tr><td>{row['rankAllTime']}</td><td>{escape(row['sponsorName'])}</td><td>{escape(row['sponsorID'])}</td><td>{escape(row['sponsorEmail'])}</td><td>{row['registrationsAllTime']}</td><td>{row['registrationsLast30d']}</td><td>{escape((row['lastRegistrationAt'] or '')[:10])}</td></tr>"
        for row in payload['topSponsorsAllTime']
    )
    sponsor_recent_rows = ''.join(
        f"<tr><td>{row['rankLast30d']}</td><td>{escape(row['sponsorName'])}</td><td>{escape(row['sponsorID'])}</td><td>{escape(row['sponsorEmail'])}</td><td>{row['registrationsLast30d']}</td><td>{row['registrationsAllTime']}</td><td>{escape((row['lastRegistrationAt'] or '')[:10])}</td></tr>"
        for row in payload['topSponsorsLast30d']
    )
    return f'''<!doctype html>
<html lang="cs">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>TOP zákazníci a sponzoři registrací</title>
  <style>
    body {{ font-family: Inter, Arial, sans-serif; background:#0f1115; color:#f5f7fb; margin:0; padding:24px; }}
    .wrap {{ max-width: 1400px; margin: 0 auto; }}
    .card {{ background:#171a21; border:1px solid #262b36; border-radius:16px; padding:20px; margin-bottom:20px; }}
    h1,h2,p {{ margin-top:0; }}
    table {{ width:100%; border-collapse:collapse; font-size:14px; }}
    th,td {{ text-align:left; padding:10px 8px; border-bottom:1px solid #262b36; vertical-align:top; }}
    th {{ color:#8b95a7; font-weight:600; }}
    .grid {{ display:grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap:16px; margin-bottom:20px; }}
    .metric {{ background:#10141b; border:1px solid #262b36; border-radius:12px; padding:16px; }}
    .metric strong {{ display:block; font-size:28px; margin-top:8px; }}
    @media (max-width: 1100px) {{ .grid {{ grid-template-columns:1fr; }} }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h1>TOP zákazníci a sponzoři registrací</h1>
      <p>Vygenerováno: {escape(generated)}</p>
      <p>Report obsahuje TOP 50 zákazníků za posledních 365 dní podle obratu a TOP 50 sponzorů podle počtu registrací navázaných na jejich SPONZOR ID, jak all-time, tak za posledních 30 dní.</p>
      <div class="grid">
        <div class="metric"><div>TOP zákazníci</div><strong>{len(payload['topCustomers'])}</strong></div>
        <div class="metric"><div>TOP sponzoři all-time</div><strong>{len(payload['topSponsorsAllTime'])}</strong></div>
        <div class="metric"><div>TOP sponzoři za 30 dní</div><strong>{len(payload['topSponsorsLast30d'])}</strong></div>
      </div>
    </div>
    <div class="card">
      <h2>TOP 50 zákazníků, posledních 365 dní</h2>
      <table>
        <thead><tr><th>#</th><th>Zákazník</th><th>Email</th><th>Objednávky</th><th>Obrat s DPH</th><th>Poslední objednávka</th></tr></thead>
        <tbody>{customer_rows}</tbody>
      </table>
    </div>
    <div class="card">
      <h2>TOP 50 sponzorů podle registrací, all-time</h2>
      <table>
        <thead><tr><th>#</th><th>Sponzor</th><th>SPONZOR ID</th><th>Email</th><th>Registrace all-time</th><th>Registrace 30 dní</th><th>Poslední registrace</th></tr></thead>
        <tbody>{sponsor_all_rows}</tbody>
      </table>
    </div>
    <div class="card">
      <h2>TOP 50 sponzorů podle nových registrací, posledních 30 dní</h2>
      <table>
        <thead><tr><th>#</th><th>Sponzor</th><th>SPONZOR ID</th><th>Email</th><th>Registrace 30 dní</th><th>Registrace all-time</th><th>Poslední registrace</th></tr></thead>
        <tbody>{sponsor_recent_rows}</tbody>
      </table>
    </div>
  </div>
</body>
</html>'''


def format_money(value):
    return f"{value:,.2f} Kč".replace(',', ' ').replace('.', ',')


def escape(value):
    return str(value).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def main():
    OUT_DATA.mkdir(parents=True, exist_ok=True)
    load_env(ENV_PATH)
    top_customers_payload = json.loads(TOP_CUSTOMERS_PATH.read_text(encoding='utf-8'))
    top_customers = [
        row for row in top_customers_payload['top50']
        if (row.get('customerKey') or '') != 'fallback:maloobchodní prodej'
        and (row.get('label') or '').strip().lower() != 'maloobchodní prodej'
    ][:50]
    users = fetch_all_users()
    top_sponsors_all_time, top_sponsors_last30 = build_sponsor_rankings(users)

    report_payload = {
        'generatedAt': NOW.isoformat(),
        'assumptions': {
            'topCustomersWindow': top_customers_payload.get('window'),
            'sponsorRegistrationsWindowRecentDays': 30,
            'sponsorRegistrationsSource': 'WPJ users.dateRegistered + users.data.sponsorID'
        },
        'topCustomers': top_customers,
        'topSponsorsAllTime': top_sponsors_all_time,
        'topSponsorsLast30d': top_sponsors_last30,
    }

    (OUT_DATA / 'report.json').write_text(json.dumps(report_payload, ensure_ascii=False, indent=2), encoding='utf-8')
    write_csv(OUT_DATA / 'top_customers_last_365d.csv', top_customers, ['rank', 'label', 'email', 'orders', 'revenueWithVat', 'lastOrderAt'])
    write_csv(OUT_DATA / 'top_sponsors_all_time.csv', top_sponsors_all_time, ['rankAllTime', 'sponsorName', 'sponsorID', 'sponsorEmail', 'registrationsAllTime', 'registrationsLast30d', 'lastRegistrationAt', 'sampleRegistrants'])
    write_csv(OUT_DATA / 'top_sponsors_last_30d.csv', top_sponsors_last30, ['rankLast30d', 'sponsorName', 'sponsorID', 'sponsorEmail', 'registrationsLast30d', 'registrationsAllTime', 'lastRegistrationAt', 'sampleRegistrants'])
    (ROOT / 'index.html').write_text(build_html(report_payload), encoding='utf-8')
    print('Built report with', len(top_customers), 'customers,', len(top_sponsors_all_time), 'all-time sponsors and', len(top_sponsors_last30), 'recent sponsors')


if __name__ == '__main__':
    main()
