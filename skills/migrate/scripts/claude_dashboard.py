"""The page that drawn.py draws, for an app that keeps dashboards of its own, as Claude does: a data file, a page that draws everything from it, and
the documents to write, in order.

Analytics Agent and BI Migration share it. It takes the same `spec` as drawn.py and calculates nothing. A tile or a chart can carry four more fields,
which drawn.py leaves alone: `id`, `value` (a tile's exact number), `counts` (what it counts) and `sql`.

    data_of(spec)                     {"rows", "meta"}, for one JSON file
    page_of(spec)                     the HTML
    shape_of(spec)                    the same as before: only the data file has to be new
    documents(spec, url, at, by)      {path: document}, once the data file has the address `url` there

Titles and notes stand in the page, where a person can edit them. Every number, state and chart is drawn from the rows, and marked with the row it
comes from. So newer numbers need a newer data file only, and what someone edited by hand stays.
"""
import hashlib
import html
import json
import math
import re
from urllib.parse import quote

SOURCE = 'numbers'
LONGEST = 250_000   # bytes in one document there

STYLE = '''.bd{display:grid;gap:var(--cds-gap-lg);font-family:var(--font-anthropic-sans);color:var(--color-fg);font-size:var(--cds-font-size-body);overflow-wrap:anywhere}
.bd h1{font-family:var(--font-anthropic-serif);font-weight:400;font-size:var(--cds-font-size-title);margin:0}
.bd h2{font-size:var(--cds-font-size-heading);font-weight:var(--cds-font-weight-medium);margin:0}
.bd p,.bd small,.bd summary,.bd dd,.bd footer{font-size:var(--cds-font-size-caption);color:var(--color-fg-muted);margin:var(--cds-gap-xs) 0 0}
.bd p:empty,.bd small:empty,.bd footer:empty,.bd dl:empty{display:none}
.bd nav{display:flex;flex-wrap:wrap;gap:var(--cds-gap-xs) var(--cds-gap-md)}
.bd nav button{background:none;border:0;padding:0;font:inherit;color:var(--color-fg-muted);text-decoration:underline;cursor:pointer}
.bd-page{display:grid;gap:var(--cds-gap-md)}
.bd-tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,200px),1fr));gap:var(--cds-gap-md)}
.bd-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,max(400px,40%)),1fr));gap:var(--cds-gap-md)}
.bd-charts>section:last-child:nth-child(odd){grid-column:1/-1}
.bd-tile,.bd-chart{background:var(--color-panel);border:1px solid var(--color-border-line);border-radius:var(--cds-radius);padding:var(--cds-pad-lg);min-width:0}
.bd-tile{container-type:inline-size}
.bd-tile a{color:inherit}
.bd-tile h2{font-size:var(--cds-font-size-caption);color:var(--color-fg-muted)}
.bd-value{font-family:var(--font-anthropic-serif);font-size:var(--cds-font-size-title);font-variant-numeric:tabular-nums;min-height:1.3em;white-space:nowrap}
.bd-tile small{display:block}
.bd .bd-state{display:table;border:1px solid var(--color-border-line);border-radius:var(--cds-radius);padding:1px 6px;margin-top:var(--cds-gap-sm)}
.bd .bd-state:empty{display:none}
.bd-plot{position:relative;min-height:120px;margin:var(--cds-gap-md) 0;font-size:var(--cds-font-size-caption);font-variant-numeric:tabular-nums}
.bd-row{display:grid;grid-template-columns:minmax(0,38%) minmax(0,1fr);gap:10px;align-items:center;margin:7px 0}
.bd-track{display:flex;align-items:center}.bd-track>*{flex:none}
.bd-bar{height:16px;min-width:2px;border-radius:3px}
.bd-num{margin-left:6px;color:var(--color-fg-muted);white-space:nowrap}
.bd-columns{display:flex;gap:2px;text-align:center}.bd-columns>div{flex:1;min-width:0}
.bd-up,.bd-down{display:flex;flex-direction:column;align-items:center}.bd-up{justify-content:flex-end}
.bd-columns .bd-bar{width:70%;max-width:56px;min-height:2px;height:auto}.bd-columns .bd-num{margin:0}
.bd-under{border-top:1px solid var(--color-border-line);padding-top:4px}
.bd-plot svg{display:block;width:100%;overflow:visible}
.bd-ends{display:flex;justify-content:space-between;gap:12px;color:var(--color-fg-muted);margin-top:6px}.bd-ends>:last-child{text-align:right}
.bd-ends .bd-num,.bd p .bd-num{margin:0}
.bd-names{display:flex;text-align:center;margin-top:6px}.bd-names>div{flex:1;min-width:0}.bd-names .bd-num{display:block;margin:0}
.bd-tip{position:absolute;pointer-events:none;background:var(--cds-surface-popover);border:1px solid var(--cds-border);box-shadow:var(--cds-shadow-popover);border-radius:var(--cds-radius);padding:4px 8px;white-space:nowrap;z-index:1}
.bd table{border-collapse:collapse;width:100%;font-size:var(--cds-font-size-caption);margin-top:var(--cds-gap-sm)}
.bd th,.bd td{border-bottom:1px solid var(--color-border-line);padding:6px 8px;text-align:left}.bd th:last-child,.bd td:last-child{text-align:right;font-variant-numeric:tabular-nums}
.bd dt{font-weight:var(--cds-font-weight-medium);margin-top:var(--cds-gap-sm)}'''

SCRIPT = r'''(() => {
  const SOURCE = 'numbers', FIRST = 30, LETTER = 6.6;
  const loaded = (el) => {
    const found = dash.data(SOURCE);
    if (found.status !== 'loading') el.classList.remove('dash-skeleton');
    return found.status === 'ok' ? found.data : null;
  };
  const one = (rows, key) => rows && rows.find((row) => row.key === key);
  const partsOf = (rows, id) => rows.filter((row) => row.kind === 'part' && row.part_of === id).sort((a, b) => a.order - b.order);
  const node = (kind, name, text) => {
    const made = document.createElement(kind);
    if (name) made.className = name;
    if (text !== undefined && text !== null) made.textContent = text;
    return made;
  };
  const marked = (el, row, field) => {
    el.dataset.source = SOURCE; el.dataset.field = field; el.dataset.where = 'key=' + encodeURIComponent(row.key);
    return el;
  };
  const number = (row) => marked(node('span', 'bd-num', row.shown), row, 'shown');
  const named = (row) => {
    const made = node('span', '', row.name);
    if (row.note) made.append(' ', node('small', '', row.note));
    return made;
  };

  dash.draw('value', (el) => {
    const row = one(loaded(el), el.dataset.key);
    el.textContent = row ? row.shown : '—';
    const words = row && row.value === null && row.shown.length > 24;   // a name can go over several lines, and a long number can't
    el.style.whiteSpace = words ? 'normal' : '';
    el.style.fontSize = words ? 'var(--cds-font-size-heading)' : `min(var(--cds-font-size-title), ${165 / el.textContent.length}cqw)`;
  });
  dash.draw('text', (el) => { const row = one(loaded(el), el.dataset.key); el.textContent = (row && row[el.dataset.field]) || ''; });
  dash.draw('exact', (el) => {
    const row = one(loaded(el), el.dataset.key);
    el.replaceChildren(...(row && row.exact ? ['Exactly ', marked(node('span', '', row.exact), row, 'exact')] : []));
  });
  dash.draw('missing', (el) => {
    const rows = (loaded(el) || []).filter((row) => row.kind === 'missing').sort((a, b) => a.order - b.order);
    el.replaceChildren(...rows.flatMap((row) => [node('dt', '', row.title), node('dd', '', row.shown)]));
  });
  dash.draw('table', (el) => {
    el.replaceChildren(...partsOf(loaded(el) || [], el.dataset.part).map((row) => {
      const line = node('tr'), name = node('td'), shown = node('td', '', row.shown);
      line.dataset.key = row.key; name.append(named(row)); line.append(name, shown);
      return line;
    }));
  });

  const scale = (parts) => {
    const values = parts.filter((row) => row.value !== null).map((row) => row.value).concat(0);
    const low = Math.min(...values);
    return [low, (Math.max(...values) - low) || 1];
  };
  const paint = (bar, value) => { bar.style.background = value < 0 ? dash.colors[1] : dash.colors[0]; return bar; };

  function bars(parts) {
    const [low, span] = scale(parts);
    const lines = parts.map((row) => {
      const line = node('div', 'bd-row'), track = node('span', 'bd-track'), space = node('i');
      const before = row.value === null ? -low / span : (Math.min(row.value, 0) - low) / span;
      space.style.width = `calc((100% - 7em) * ${before})`;
      track.append(space);
      if (row.value !== null) {
        const bar = paint(node('b', 'bd-bar'), row.value);
        bar.style.width = `calc((100% - 7em) * ${Math.abs(row.value) / span})`;
        track.append(bar);
      }
      track.append(number(row));
      line.append(named(row), track);
      return line;
    });
    if (lines.length <= FIRST) return lines;
    const more = node('details');
    more.append(node('summary', '', `${lines.length - FIRST} more`), ...lines.slice(FIRST));
    return [...lines.slice(0, FIRST), more];
  }

  function columns(parts) {
    const [low, span] = scale(parts), up = 160 * (span + low) / span, down = 160 * -low / span, box = node('div', 'bd-columns');
    box.append(...parts.map((row) => {
      const all = node('div'), top = node('div', 'bd-up'), under = node('div', 'bd-under'), bottom = node('div', 'bd-down');
      top.style.height = `${up + 20}px`; bottom.style.height = `${down + (low < 0 ? 20 : 0)}px`; under.append(named(row));
      if (row.value !== null) {
        const bar = paint(node('b', 'bd-bar'), row.value);
        bar.style.height = `${160 * Math.abs(row.value) / span}px`;
        if (row.value < 0) bottom.append(bar, number(row)); else top.append(number(row), bar);
      } else top.append(number(row));
      all.append(top, under, bottom);
      return all;
    }));
    return [box];
  }

  function line(parts, width, roomy) {
    const [low, span] = scale(parts), svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), high = 170;
    const across = (at) => roomy ? width * (at + 0.5) / parts.length : 4 + (width - 8) * at / (parts.length - 1);
    const down = (value) => 8 + (high - 16) * (1 - (value - low) / span);
    const draw = (kind, about, style) => {
      const made = document.createElementNS(svg.namespaceURI, kind);
      Object.entries(about).forEach(([name, value]) => made.setAttribute(name, value));
      Object.assign(made.style, style); svg.append(made);
      return made;
    };
    svg.setAttribute('viewBox', `0 0 ${width} ${high}`); svg.setAttribute('height', high); svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', parts.map((row) => `${row.name}: ${row.shown}`).join(', '));
    draw('line', {x1: 0, x2: width, y1: down(0), y2: down(0)}, {stroke: 'var(--cds-chart-grid)'});
    let piece = [];
    const close = () => { if (piece.length) draw('polyline', {points: piece.join(' ')}, {fill: 'none', stroke: dash.colors[0], strokeWidth: 2}); piece = []; };
    parts.forEach((row, at) => { if (row.value === null) close(); else piece.push(`${across(at)},${down(row.value)}`); });
    close();
    parts.forEach((row, at) => { if (row.value !== null && parts.length <= FIRST) draw('circle', {cx: across(at), cy: down(row.value), r: 3.5}, {fill: dash.colors[0]}); });
    const tip = node('div', 'bd-tip'), dot = draw('circle', {r: 5}, {fill: dash.colors[0]});
    tip.hidden = true; dot.style.display = 'none';
    const away = () => { tip.hidden = true; dot.style.display = 'none'; };
    const show = (event) => {
      const at = d3.least(parts.keys(), (each) => Math.abs(across(each) - d3.pointer(event, svg)[0])), row = parts[at];
      if (row.value === null) return away();
      tip.textContent = `${row.name}: ${row.shown}`; tip.hidden = false;
      tip.style.left = `${Math.max(0, Math.min(width - tip.offsetWidth, across(at) - tip.offsetWidth / 2))}px`;
      tip.style.top = `${Math.max(0, down(row.value) - 38)}px`;
      dot.style.display = ''; dot.setAttribute('cx', across(at)); dot.setAttribute('cy', down(row.value));
    };
    svg.addEventListener('pointermove', show); svg.addEventListener('pointerdown', show); svg.addEventListener('pointerleave', away);
    if (roomy) {
      const names = node('div', 'bd-names');
      names.append(...parts.map((row) => { const each = node('div'); each.append(named(row), number(row)); return each; }));
      return [svg, names, tip];
    }
    const ends = node('div', 'bd-ends');
    ends.append(...[parts[0], parts[parts.length - 1]].map((row) => { const each = node('span'); each.append(named(row), document.createElement('br'), number(row)); return each; }));
    const drawn = parts.filter((row) => row.value !== null), said = node('p');
    if (drawn.length > 2) {
      const top = d3.greatest(drawn, (row) => row.value), bottom = d3.least(drawn, (row) => row.value);
      said.append('Highest: ', top.name + ', ', number(top), '. Lowest: ', bottom.name + ', ', number(bottom), '.');
    }
    return [svg, ends, said, tip];
  }

  dash.draw('chart', (el) => {
    const rows = loaded(el), width = el.clientWidth;
    if (!rows) { el.replaceChildren(node('p', '', dash.data(SOURCE).status === 'error' ? 'The numbers of this chart didn’t load.' : '')); return; }
    const parts = partsOf(rows, el.dataset.part), kind = el.dataset.kind;
    el.style.minHeight = '0';
    if (!parts.length || kind === 'table' || parts.every((row) => row.value === null)) { el.replaceChildren(); return; }
    const widest = Math.max(...parts.flatMap((row) => [String(row.shown), ...`${row.name} ${row.note || ''}`.split(/\s+/)].map((text) => text.length)));
    const roomy = parts.length * (widest + 1) * LETTER <= width;
    el.replaceChildren(...(kind === 'line' && parts.length > 1 ? line(parts, width, roomy) : kind === 'column' && roomy ? columns(parts) : bars(parts)));
  });

  dash.onData(() => {
    const found = dash.data(SOURCE);
    document.querySelectorAll('.bd-folded').forEach((each) => {
      const parts = found.status === 'ok' ? partsOf(found.data, each.dataset.part) : [];
      each.hidden = !parts.length;
      if (parts.length && parts.every((row) => row.value === null)) each.open = true;
    });
  });
  document.querySelectorAll('.bd nav button').forEach((each) => each.addEventListener('click', () => {
    document.querySelectorAll('#' + each.dataset.to).forEach((page) => page.scrollIntoView());
  }));
  window.addEventListener('beforeprint', () => document.querySelectorAll('.bd details').forEach((each) => { each.open = true; }));
})();'''


def escape(text):
    return html.escape(str('' if text is None else text), quote=True)


def finite(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def pages_of(spec):
    """Each page with its tiles and charts, and a name for each that stays the same as long as the dashboard does."""
    for at, page in enumerate(spec.get('pages') or [spec], 1):
        yield page, *([(str(each.get('id') or f'p{at}{kind}{n}'), each) for n, each in enumerate(page.get(kind) or [], 1)] for kind in ('tiles', 'charts'))


def rows_of(spec):
    def row(key, kind, **about):
        return {'key': key, 'kind': kind, 'part_of': '', 'order': 0, 'page': '', 'title': '', 'name': '', 'value': None, 'shown': '', 'exact': '', 'note': '',
                'state': '', 'counts': '', **{name: '' if each is None and name != 'value' else each for name, each in about.items()}}
    rows = [row('subtitle', 'text', shown=spec.get('subtitle')), row('footer', 'text', shown=spec.get('footer'))]
    for page, tiles, charts in pages_of(spec):
        title = page.get('title') if spec.get('pages') else ''
        for key, tile in tiles:
            exact = tile.get('exact') if tile.get('exact') and str(tile['exact']) not in str(tile.get('text')) else ''
            rows.append(row(key, 'tile', page=title, title=tile.get('title'), value=finite(tile.get('value')), shown=tile.get('text'), exact=exact, state=tile.get('status'), counts=tile.get('counts')))
        for key, chart in charts:
            rows.append(row(key, 'chart', page=title, title=chart.get('title'), state=chart.get('status'), counts=chart.get('counts')))
            rows += [row(f'{key}.{n}', 'part', part_of=key, order=n, page=title, title=chart.get('title'), name=part.get('name'), value=finite(part.get('value')), shown=part.get('text'),
                         note=part.get('note'), state=chart.get('status')) for n, part in enumerate(chart.get('parts') or [], 1)]
    return rows + [row(f'missing.{n}', 'missing', order=n, title=each.get('title'), shown=each.get('why')) for n, each in enumerate(spec.get('missing') or [], 1)]


def queries_of(spec):
    """Every query once, under the names of the numbers that it gives."""
    found = {}
    for page, tiles, charts in pages_of(spec):
        for _, each in (*tiles, *charts):
            if each.get('sql'):
                found.setdefault(each['sql'], []).append(str(each.get('title')))
    return [{'label': ', '.join(dict.fromkeys(titles)), 'value': sql, 'type': 'code', 'lang': 'sql'} for sql, titles in found.items()]


def drawn(tag, name, key, field=None, **about):
    """An element that the page's script fills from one row."""
    marks = f' data-source="{SOURCE}" data-field="{field}" data-where="key={quote(key)}"' if field else ''
    more = ''.join(f' {each.rstrip("_")}="{escape(text)}"' for each, text in about.items())
    return f'<{tag} data-draw="{name}" data-key="{escape(key)}"{marks}{more}></{tag}>'


def tile_in(key, tile):
    title = escape(tile.get('title'))
    if re.fullmatch(r'https://[^\s"<>]+', str(tile.get('link') or '')):
        title = f'<a href="{escape(tile["link"])}">{title}</a>'
    note = f'<p>{escape(tile["note"])}</p>' if tile.get('note') else ''
    value = drawn('div', 'value', key, 'shown', class_='bd-value dash-skeleton').replace('></div>', '>—</div>')
    return (f'<article class="bd-tile" id="{name_of(key)}" data-embeddable><h2>{title}</h2>{value}'
            f'{drawn("small", "exact", key)}{note}{drawn("p", "text", key, "state", class_="bd-state")}</article>')


def chart_in(key, chart):
    note = f'<p>{escape(chart["note"])}</p>' if chart.get('note') else ''
    by = (list(chart.get('columns') or []) + ['', ''])[:2] if chart.get('columns') else (', '.join(map(str, chart.get('by') or [])), '')
    table = (f'<table data-source="{SOURCE}" data-row-key="key"><thead><tr><th data-field="name">{escape(by[0] or "Part")}</th><th data-field="shown">{escape(by[1] or "Number")}</th></tr></thead>'
             f'<tbody data-draw="table" data-part="{escape(key)}"></tbody></table>')
    plain = chart.get('kind') == 'table'
    folded = f'<details class="bd-folded" data-part="{escape(key)}"><summary>As a table</summary>{table}</details>'
    picture = '' if plain else (f'<div class="bd-plot dash-skeleton" data-draw="chart" data-part="{escape(key)}" data-kind="{escape(chart.get("kind"))}" data-source="{SOURCE}"></div>')
    return (f'<section class="bd-chart" id="{name_of(key)}" data-embeddable><h2>{escape(chart.get("title"))}</h2>{note}{drawn("p", "text", key, "state", class_="bd-state")}'
            f'{picture}{table if plain else folded}</section>')


def name_of(key):
    return 'n-' + re.sub(r'[^A-Za-z0-9_-]', '-', key)


def page_of(spec):
    pages = list(pages_of(spec))
    if not any(tiles or charts for _, tiles, charts in pages):
        raise ValueError('A dashboard page needs at least one tile or chart.')
    body = '<nav>%s</nav>' % ''.join(f'<button type="button" data-to="page-{at}">{escape(page.get("title"))}</button>' for at, (page, *_) in enumerate(pages, 1)) if len(pages) > 1 else ''
    for at, (page, tiles, charts) in enumerate(pages, 1):
        body += (f'<div class="bd-page" id="page-{at}">' + (f'<h2>{escape(page.get("title"))}</h2>' if len(pages) > 1 else '')
                 + (f'<div class="bd-tiles">{"".join(tile_in(*each) for each in tiles)}</div>' if tiles else '')
                 + (f'<div class="bd-charts">{"".join(chart_in(*each) for each in charts)}</div>' if charts else '') + '</div>')
    missing = '<details><summary>Not on this page</summary><dl data-draw="missing"></dl></details>' if spec.get('missing') else ''
    rules = ''.join(f'<dt>{escape(each.get("title"))}</dt><dd>{escape(each.get("text"))}</dd>' for each in spec.get('rules') or [])
    rules = f'<details><summary>How each number is counted</summary><dl>{rules}</dl></details>' if rules else ''
    return (f'<meta name="dash-one-writer"><meta name="dash-form" content="dashboard"><style>{STYLE}</style><div class="bd"><header><h1>{escape(spec.get("title"))}</h1>'
            f'{drawn("p", "text", "subtitle", "shown")}</header>{body}{missing}{rules}{drawn("footer", "text", "footer", "shown")}</div><script>{SCRIPT}</script>')


def data_of(spec):
    return {'rows': rows_of(spec), 'meta': queries_of(spec)}


def shape_of(spec):
    """Changes with the titles, notes, tiles and charts, and not with a number, a state or how the page is drawn. While it stays the same, only a
    newer data file is needed, so an update of the plugin doesn't undo what someone edited by hand."""
    return hashlib.sha256(page_of(spec).replace(STYLE, '').replace(SCRIPT, '').encode()).hexdigest()


def documents(spec, url, at, by):
    """In the order in which they are written. `at` is the time now, with its offset, and `by` the plugin's name."""
    page = page_of(spec)
    if len(json.dumps(page).encode()) > LONGEST:
        raise ValueError('This dashboard has too many tiles and charts for one page there.')
    return {'dash/meta': {'title': str(spec.get('title')), 'lang': 'en'},
            f'datasets/{SOURCE}': {'title': 'The numbers on this page', 'description': 'Every number as it was worked out, with the query behind it.',
                                   'source': {'kind': 'file', 'url': url, 'name': f'{SOURCE}.json', 'format': 'json'}, 'updated': {'at': at, 'by': by}},
            'files/index.html': {'text': page}}
