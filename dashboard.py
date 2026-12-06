"""Offline Medi-Cal language-access planning. Run: .venv/bin/python dashboard.py"""
from functools import lru_cache
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse
import argparse
import csv
import gzip
import io
import json
import time

import pandas as pd
import medi_cal_analysis as analysis
from medi_cal_analysis.data import CALIFORNIA_COUNTIES, normalize_county, normalize_month

ROOT = Path(__file__).resolve().parent
GEOMETRY_PATH = ROOT / 'data/california_counties.geojson'
LANGUAGE_LABELS = {
    'asl': 'ASL', 'missing_unknown': 'Missing/Unknown', 'unknown': 'Unknown',
    'other_non_eng': 'Other non-English', 'other_sign': 'Other sign language',
}


def records(frame):
    """Keep nullable pandas values as JSON null, including all-unavailable sums."""
    return json.loads(frame.to_json(orient='records', double_precision=15))


class Dataset:
    def __init__(self, path):
        self.data = analysis.load_data(path)
        self.months = analysis.get_available_months(self.data)
        self.languages = analysis.get_available_languages(self.data)
        if any(set(group['county']) != set(CALIFORNIA_COUNTIES) for _, group in self.data.groupby('month_of_eligibility')):
            raise ValueError('The dashboard requires all 58 county rows in each month. Rebuild or restore the canonical snapshot.')
        self.source = {
            'file': str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else path.name,
            'sha256': sha256(path.read_bytes()).hexdigest(),
            'rows': len(self.data), 'first_month': self.months[0], 'last_month': self.months[-1],
            'publisher': 'California Department of Health Care Services',
        }

    def metadata(self):
        return {
            'months': self.months,
            'languages': [{'id': item, 'label': LANGUAGE_LABELS.get(item, item.replace('_', ' ').title())} for item in self.languages],
            'counties': list(CALIFORNIA_COUNTIES), 'source': self.source,
            'defaults': {'month': self.months[-1], 'language': 'spanish' if 'spanish' in self.languages else self.languages[0], 'county': 'Los Angeles'},
        }

    @lru_cache(maxsize=128)
    def comparison(self, month, language):
        ranking = analysis.get_county_ranking(self.data, month, language)
        publication = self.data[['month_of_eligibility', 'county', 'status', 'date_of_data']]
        ranking = ranking.merge(publication, on=['month_of_eligibility', 'county'], validate='one_to_one')
        return {'source_sha256': self.source['sha256'], 'month': month, 'language': language,
                'overview': records(analysis.get_month_summary(self.data, month, language))[0], 'counties': records(ranking)}

    @lru_cache(maxsize=512)
    def county(self, month, language, county):
        detail = records(analysis.get_county_summary(self.data, month, language, county))[0]
        publication = self.data.loc[self.data['month_of_eligibility'].eq(month) & self.data['county'].eq(county), ['status', 'date_of_data']]
        detail.update(records(publication)[0])
        # The trend uses the same validated numerator as the comparison, without
        # re-reading a different raw snapshot or summing monthly observations.
        trend = self.data.loc[self.data['county'].eq(county), ['month_of_eligibility', f'language__{language}']].rename(columns={f'language__{language}': 'selected_language_count'})
        return {'source_sha256': self.source['sha256'], 'county': detail,
                'age_sex': records(analysis.get_age_sex_summary(self.data, month, county)),
                'race_ethnicity': records(analysis.get_race_ethnicity_summary(self.data, month, county)),
                'trend': records(trend.sort_values('month_of_eligibility'))}


@lru_cache(maxsize=2)
def _dataset(path, modified, size):
    return Dataset(Path(path))


def load_dataset(path=analysis.DEFAULT_DATA_PATH):
    path = Path(path).resolve()
    stat = path.stat()
    return _dataset(str(path), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=2)
def _geometry(path, modified, size):
    geometry = json.loads(Path(path).read_text())
    features = geometry.get('features', [])
    names = [feature['properties']['county'] for feature in features]
    if geometry.get('type') != 'FeatureCollection' or len(names) != 58 or set(names) != set(CALIFORNIA_COUNTIES):
        raise ValueError('County geometry must match all 58 canonical California county names exactly.')
    for feature in features:
        if feature['geometry']['type'] not in {'Polygon', 'MultiPolygon'}:
            raise ValueError('County geometry must contain polygons.')
    return geometry


def load_geometry(path=GEOMETRY_PATH):
    path = Path(path).resolve()
    stat = path.stat()
    return _geometry(str(path), stat.st_mtime_ns, stat.st_size)


class Application:
    """Small same-origin JSON views; analysis and validity rules stay in Python."""
    def __init__(self, data_path=analysis.DEFAULT_DATA_PATH, geometry_path=GEOMETRY_PATH):
        self.data_path, self.geometry_path = data_path, geometry_path

    def response(self, target):
        route = urlparse(target)
        try:
            if route.path in {'/', '/app.js', '/styles.css'}:
                name, mime = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'), '/styles.css': ('styles.css', 'text/css')}[route.path]
                return 200, mime, (ROOT / 'web' / name).read_bytes()
            if route.path == '/api/geometry':
                value = load_geometry(self.geometry_path)
            elif route.path in {'/api/metadata', '/api/comparison', '/api/county', '/api/export.csv'}:
                dataset = load_dataset(self.data_path)
                if route.path == '/api/metadata':
                    value = dataset.metadata()
                else:
                    query = parse_qs(route.query, keep_blank_values=True)
                    expected = {'month', 'language', 'county'} if route.path == '/api/county' else {'month', 'language'}
                    if set(query) != expected or any(len(values) != 1 or not values[0] for values in query.values()):
                        raise ValueError('Choose one valid value for each required filter: ' + ', '.join(sorted(expected)))
                    month, language = normalize_month(query['month'][0]), query['language'][0]
                    if month not in dataset.months or language not in dataset.languages:
                        raise ValueError('The selected month or language is unavailable. Reload to refresh filter options.')
                    if route.path == '/api/county':
                        value = dataset.county(month, language, normalize_county(query['county'][0]))
                    else:
                        value = dataset.comparison(month, language)
                        if route.path == '/api/export.csv':
                            stream = io.StringIO(newline='')
                            fields = ['month_of_eligibility', 'language', 'county', 'rank', 'selected_language_count', 'county_total_eligibles', 'county_total_is_complete', 'language_share', 'language_share_unavailable_reason', 'status', 'date_of_data', 'source_sha256']
                            writer = csv.DictWriter(stream, fields, extrasaction='ignore', lineterminator='\r\n')
                            writer.writeheader()
                            for row in value['counties']:
                                writer.writerow({**row, 'source_sha256': dataset.source['sha256']})
                            return 200, 'text/csv', stream.getvalue().encode('utf-8-sig')
            else:
                return 404, 'application/json', b'{"error":"Page not found."}'
            return 200, 'application/json', json.dumps(value, allow_nan=False, separators=(',', ':')).encode()
        except ValueError as error:
            return 400, 'application/json', json.dumps({'error': str(error)}).encode()
        except (OSError, KeyError):
            return 503, 'application/json', json.dumps({'error': 'The local dataset or county boundaries could not be loaded. Check the files and restart the dashboard.'}).encode()


def make_handler(application):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status, mime, content = application.response(self.path)
            self.send_response(status)
            self.send_header('Content-Type', mime + '; charset=utf-8')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Vary', 'Accept-Encoding')
            if 'gzip' in self.headers.get('Accept-Encoding', '') and len(content) > 1024:
                content = gzip.compress(content)
                self.send_header('Content-Encoding', 'gzip')
            if urlparse(self.path).path == '/api/export.csv' and status == 200:
                self.send_header('Content-Disposition', 'attachment; filename="medi-cal-county-comparison.csv"')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            try:
                self.wfile.write(content)
            except (BrokenPipeError, ConnectionResetError):
                pass  # A newer filter request superseded this response.
    return Handler


def _format_count(value):
    """Format nullable dashboard values for Streamlit metric cards."""
    return 'Unavailable' if value is None or pd.isna(value) else f'{int(value):,}'


def _format_percent(value):
    """Format nullable fractional shares as percentages."""
    if value is None or pd.isna(value):
        return 'Unavailable'
    return '<0.1%' if 0 < value < 0.001 else f'{float(value):.1%}'


def streamlit_map_features(geometry, county_rows):
    """Join strict-JSON county metrics to GeoJSON without pandas NaN coercion."""
    metric_by_county = {row['county']: row for row in county_rows}
    features = []
    for feature in geometry['features']:
        name = feature['properties']['county']
        row = metric_by_county[name]
        features.append({
            **feature,
            'county': name,
            'selected_language_count': row['selected_language_count'],
            'county_total_eligibles': row['county_total_eligibles'],
            'language_share': row['language_share'],
        })
    return features


AGE_LABELS = {
    'age_00_18': '0–18', 'age_19_44': '19–44', 'age_45_64': '45–64', 'age_65_plus': '65+',
}
RACE_LABELS = {
    'ai_an': 'American Indian / Alaska Native', 'asian': 'Asian', 'black': 'Black',
    'hispanic': 'Hispanic', 'not_reported': 'Not reported', 'white': 'White',
}
SHARE_REASONS = {
    'missing_language_count': 'Language count is suppressed or absent',
    'incomplete_county_total': 'County total is incomplete',
    'missing_county_total': 'County total is unavailable',
    'nonpositive_county_total': 'County total is zero',
}
POPULATION_METRICS = {
    'Eligible count': ('selected_language_count', ',.0f'),
    'Share of county eligibles': ('language_share', '.1%'),
}
LANGUAGE_COLORS = ['#126d71', '#88591b', '#5855a4', '#a44865']


def _streamlit_language_comparison(st, dataset, month, county, primary_language, labels, county_view):
    st.subheader(f'Compare languages in {county} County')
    county_total = _format_count(county_view['county']['county_total_eligibles'])
    st.caption(f'{_month_label(month)} · County Medi-Cal eligibles: {county_total}')
    comparison_options = [item for item in labels if item != primary_language]
    previous = st.session_state.get('comparison_languages')
    if previous is None:
        st.session_state.comparison_languages = [
            item for item in ('mandarin', 'vietnamese') if item in comparison_options
        ]
    elif primary_language in previous:
        st.session_state.comparison_languages = [item for item in previous if item != primary_language]
    additional = st.multiselect(
        f'Compare {labels[primary_language]} with',
        comparison_options,
        format_func=labels.__getitem__,
        max_selections=3,
        key='comparison_languages',
    )
    language_ids = [primary_language, *additional]
    snapshot = []
    for item in language_ids:
        selected = (
            county_view['county'] if item == primary_language
            else records(analysis.get_county_summary(dataset.data, month, item, county))[0]
        )
        snapshot.append({
            'Language': labels[item],
            'Eligible count': _format_count(selected['selected_language_count']),
            'Share of county eligibles': _format_percent(selected['language_share']),
            'Availability': SHARE_REASONS.get(selected['language_share_unavailable_reason'], 'Published'),
        })
    st.dataframe(pd.DataFrame(snapshot), hide_index=True, width='stretch')

    baseline_guidance = 'To change the baseline language, use **Primary language** at the top of the dashboard.'
    with st.expander('Compare monthly trends'):
        metric = st.radio('Trend measure', list(POPULATION_METRICS), horizontal=True)
        field, number_format = POPULATION_METRICS[metric]
        colors = {'domain': [labels[item] for item in language_ids], 'range': LANGUAGE_COLORS[:len(language_ids)]}
        trends = []
        for item in language_ids:
            trend = analysis.get_county_language_trend(dataset.data, county, item)
            # Separate line segments across unavailable months and keep isolated points.
            trend['Segment'] = trend[field].isna().cumsum()
            trend['Language'] = labels[item]
            trends.extend(records(trend))

        if not any(row[field] is not None for row in trends):
            st.info('No published values for this measure. Try eligible count, another language, or another county.')
            st.caption(baseline_guidance)
            return
        time_axis = {
            'field': 'month_of_eligibility', 'type': 'temporal',
            'title': 'Eligibility month', 'axis': {'format': '%Y'}, 'scale': {'type': 'utc'},
        }
        st.vega_lite_chart({
            'data': {'values': [{**row, 'month_of_eligibility': row['month_of_eligibility'] + '-01'} for row in trends]},
            'encoding': {'x': time_axis},
            'layer': [
                {
                    'data': {'values': [{'month_of_eligibility': month + '-01'}]},
                    'mark': {'type': 'rule', 'color': '#6b7280', 'strokeDash': [4, 4]},
                },
                {
                    'mark': {'type': 'line', 'point': {'size': 12}, 'strokeWidth': 2},
                    'encoding': {
                        'y': {'field': field, 'type': 'quantitative', 'title': metric, 'axis': {'format': number_format}},
                        'color': {'field': 'Language', 'type': 'nominal', 'scale': colors,
                                  'legend': {'orient': 'bottom', 'title': None}},
                        'detail': {'field': 'Segment', 'type': 'nominal'},
                        'tooltip': [
                            {'field': 'Language', 'type': 'nominal'},
                            {**time_axis, 'format': '%B %Y'},
                            {'field': field, 'type': 'quantitative', 'title': metric, 'format': number_format},
                        ],
                    },
                },
            ],
            'height': 270,
        }, width='stretch')
        st.caption(
            f'The dashed line marks {_month_label(month)}. Gaps indicate unavailable values. {baseline_guidance}'
        )


def _month_label(month):
    return pd.Timestamp(month).strftime('%B %Y')


def _streamlit_coverage_exclusions(st, county_rows):
    by_reason = {}
    for row in sorted(county_rows, key=lambda row: row['county']):
        if row['language_share'] is None:
            reason = SHARE_REASONS[row['language_share_unavailable_reason']]
            by_reason.setdefault(reason, []).append(row['county'])

    excluded = sum(len(counties) for counties in by_reason.values())
    if excluded == 0:
        return
    noun = 'county' if excluded == 1 else 'counties'
    with st.expander(f'Coverage details · {excluded} {noun} excluded from the share'):
        for reason, counties in sorted(by_reason.items()):
            st.markdown(f'**{reason}** ({len(counties)})')
            if len(counties) == len(county_rows):
                st.write(f'All {len(counties)} counties.')
            else:
                st.write(', '.join(counties))


def streamlit_main():
    """Render the dashboard inside Streamlit without starting a second server."""
    import streamlit as st

    st.set_page_config(
        page_title='Medi-Cal language-access planning',
        page_icon='🏥',
        layout='wide',
    )
    st.markdown(
        """
        <style>
        .block-container {max-width: 1400px; padding-top: 4rem;}
        [data-testid="stMetric"] {background: #f4f8f5; border: 1px solid #dce7df;
            border-radius: .5rem; padding: .8rem 1rem;}
        .st-key-county_detail_metrics [data-testid="stColumn"] {
            background: #f4f8f5; border-radius: .5rem;
        }
        .st-key-county_detail_metrics [data-testid="stMetric"] {
            background: transparent; border: 0; padding: 0;
        }
        [data-testid="stMetricLabel"] p,
        [data-testid="stMetricValue"] > div {white-space: normal; overflow-wrap: anywhere;}
        [data-testid="stMetricValue"] {font-size: clamp(1.05rem, 2.2vw, 2rem);}
        </style>
        """,
        unsafe_allow_html=True,
    )

    try:
        dataset = load_dataset()
        geometry = load_geometry()
    except (OSError, ValueError, KeyError) as error:
        st.error(f'Cannot load the bundled dashboard data: {error}')
        st.stop()

    metadata = dataset.metadata()
    language_labels = {item['id']: item['label'] for item in metadata['languages']}

    st.caption('58 COUNTIES · ONE CONNECTED VIEW')
    st.title('Medi-Cal language-access planning')
    st.write(
        'Find populations to examine more closely. Choose a month, primary '
        'language, and county to compare language count, concentration, and '
        'countywide demographic context.'
    )

    filter_columns = st.columns(3)
    with filter_columns[0]:
        month = st.selectbox(
            'Eligibility month',
            options=list(reversed(metadata['months'])),
            index=0,
        )
    with filter_columns[1]:
        language = st.selectbox(
            'Primary language',
            options=metadata['languages'],
            index=next(
                (index for index, item in enumerate(metadata['languages'])
                 if item['id'] == metadata['defaults']['language']),
                0,
            ),
            format_func=lambda item: item['label'],
        )['id']
    with filter_columns[2]:
        county = st.selectbox(
            'Selected county',
            options=metadata['counties'],
            index=metadata['counties'].index(metadata['defaults']['county']),
            key='selected_county',
        )

    comparison = dataset.comparison(month, language)
    county_view = dataset.county(month, language, county)
    overview = comparison['overview']
    county_detail = county_view['county']
    language_label = language_labels[language]

    st.subheader('Statewide coverage')
    metrics = st.columns(4)
    metrics[0].metric('Observed county subtotal', _format_count(overview['observed_language_count']))
    metrics[1].metric(
        'Published language counts',
        f"{overview['language_count_available_counties']} / {overview['county_count']} counties",
    )
    metrics[2].metric(
        'Counties with usable shares',
        f"{overview['language_share_available_counties']} / {overview['county_count']}",
    )
    if overview['language_share'] is not None:
        metrics[3].metric('Complete statewide share', _format_percent(overview['language_share']))
        st.caption('All 58 counties have published counts and complete totals.')
    else:
        metrics[3].metric('Share in reporting counties', _format_percent(overview['matched_county_language_share']))
        coverage = overview['language_share_available_counties']
        if coverage:
            st.caption(
                f'The share uses combined language counts and combined Medi-Cal totals for the same '
                f'{coverage} counties. The complete statewide share requires data from all 58 counties.'
            )
        else:
            st.caption('No counties have both a published language count and a complete, positive total for this selection.')
    st.caption('The observed subtotal includes published county counts only.')
    _streamlit_coverage_exclusions(st, comparison['counties'])

    comparison_frame = pd.DataFrame(comparison['counties'])
    mapped_features = streamlit_map_features(geometry, comparison['counties'])

    # Recreate the point selection after a county change so a previous map
    # choice can be clicked again after selecting a different county elsewhere.
    map_key = f'county_map_{county}'

    def select_county_from_map():
        selection = st.session_state[map_key]['selection'].get('county_pick', [])
        if selection and selection[0]['county'] in metadata['counties']:
            st.session_state.selected_county = selection[0]['county']

    map_column, detail_column = st.columns([1.15, 1])
    with map_column:
        st.subheader('Explore California')
        st.caption(f'{month} · {language_label}. Click a county to see its details and trend.')
        map_spec = {
            'description': 'California county map. Click a county or use the Selected county dropdown.',
            'data': {'values': mapped_features},
            'params': [{
                'name': 'county_pick',
                'select': {'type': 'point', 'fields': ['county'], 'toggle': False, 'clear': False},
            }],
            'mark': {'type': 'geoshape', 'invalid': None, 'cursor': 'pointer'},
            'projection': {'type': 'mercator'},
            'encoding': {
                'color': {
                    'condition': {
                        'test': 'isValid(datum.selected_language_count)',
                        'field': 'selected_language_count', 'type': 'quantitative',
                        'scale': {'scheme': 'blues'}, 'legend': {'title': 'Language count'},
                    },
                    'value': '#ccd3db',
                },
                'stroke': {
                    'condition': {'test': f'datum.county === {json.dumps(county)}', 'value': '#173a5a'},
                    'value': '#ffffff',
                },
                'strokeWidth': {
                    'condition': {'test': f'datum.county === {json.dumps(county)}', 'value': 2},
                    'value': 0.55,
                },
                'tooltip': [
                    {'field': 'county', 'type': 'nominal', 'title': 'County'},
                    {'field': 'selected_language_count', 'type': 'quantitative', 'title': 'Language count', 'format': ','},
                    {'field': 'county_total_eligibles', 'type': 'quantitative', 'title': 'County total', 'format': ','},
                    {'field': 'language_share', 'type': 'quantitative', 'title': 'Language share', 'format': '.1%'},
                ],
            },
            'height': 520,
        }
        st.vega_lite_chart(
            map_spec, width='stretch', key=map_key,
            on_select=select_county_from_map, selection_mode='county_pick',
        )
        st.caption('Blue shows published counts, gray indicates unavailable counts, and the dark outline marks the selected county.')

    with detail_column:
        st.subheader(f'{county} County')
        with st.container(key='county_detail_metrics'):
            language_card, total_card, share_card = st.columns(3, border=True)
            language_card.metric(f'{language_label} count', _format_count(county_detail['selected_language_count']))
            total_card.metric('County total eligibles', _format_count(county_detail['county_total_eligibles']))
            share_card.metric('Language share', _format_percent(county_detail['language_share']))
        if county_detail['language_share'] is None:
            reason = SHARE_REASONS.get(county_detail['language_share_unavailable_reason'], 'Source value is unavailable')
            st.info(f'{reason}.')
        st.caption(
            f"Source status: {county_detail.get('status') or 'not supplied'} · "
            f"Data date: {county_detail.get('date_of_data') or 'not supplied'}"
        )
        st.markdown('#### Language count over time')
        trend = pd.DataFrame(county_view['trend']).rename(columns={
            'month_of_eligibility': 'Month',
            'selected_language_count': language_label,
        })
        trend['Month'] = pd.to_datetime(trend['Month'], format='%Y-%m')
        st.line_chart(trend, x='Month', y=language_label, color='#276a8c')
        st.caption('Gaps indicate unavailable counts; monthly observations are not unique people across time.')

    st.subheader('Compare all counties')
    table = comparison_frame[[
        'rank', 'county', 'selected_language_count', 'county_total_eligibles',
        'language_share', 'language_share_unavailable_reason',
    ]].rename(columns={
        'rank': 'Count rank', 'county': 'County',
        'selected_language_count': f'{language_label} count',
        'county_total_eligibles': 'County total',
        'language_share': 'Language share',
        'language_share_unavailable_reason': 'Unavailable reason',
    })
    table['Count rank'] = table['Count rank'].astype('Int64')
    table['Unavailable reason'] = table['Unavailable reason'].map(SHARE_REASONS)
    st.dataframe(
        table.style.format({'Language share': _format_percent}),
        width='stretch',
        hide_index=True,
        column_config={
            'Count rank': st.column_config.NumberColumn(format='%d'),
            f'{language_label} count': st.column_config.NumberColumn(format='localized'),
            'County total': st.column_config.NumberColumn(format='localized'),
        },
    )
    export_status, _, export_body = Application().response(
        '/api/export.csv?' + urlencode({'month': month, 'language': language})
    )
    if export_status == 200:
        st.download_button(
            'Download county comparison CSV',
            data=export_body,
            file_name=f'medi-cal-{month}-{language}.csv',
            mime='text/csv',
        )

    _streamlit_language_comparison(st, dataset, month, county, language, language_labels, county_view)

    st.subheader('All Medi-Cal eligibles in this county')
    st.caption(
        'These charts describe the whole county eligible population, not the '
        'selected-language subgroup. Changing language does not change them.'
    )
    demographic_columns = st.columns(2)
    age_sex = pd.DataFrame(county_view['age_sex']).rename(columns={
        'age_group': 'Age group', 'sex': 'Sex', 'eligible_count': 'Eligible count',
    })
    race = pd.DataFrame(county_view['race_ethnicity']).rename(columns={
        'race_ethnicity': 'Race/ethnicity', 'eligible_count': 'Eligible count',
    })
    age_sex['Age group'] = age_sex['Age group'].map(AGE_LABELS)
    age_sex['Sex'] = age_sex['Sex'].str.title()
    race['Race/ethnicity'] = race['Race/ethnicity'].map(RACE_LABELS)
    with demographic_columns[0]:
        st.markdown('#### Age and sex')
        st.bar_chart(age_sex, x='Age group', y='Eligible count', color='Sex')
        missing = age_sex.loc[age_sex['Eligible count'].isna()]
        if not missing.empty:
            st.caption('Unavailable: ' + ', '.join(missing['Age group'] + ' ' + missing['Sex']) + '.')
    with demographic_columns[1]:
        st.markdown('#### Race and ethnicity')
        st.bar_chart(race, x='Race/ethnicity', y='Eligible count', horizontal=True)
        missing = race.loc[race['Eligible count'].isna(), 'Race/ethnicity']
        if not missing.empty:
            st.caption('Unavailable because one or more age groups are missing: ' + ', '.join(missing) + '.')

    st.divider()
    st.markdown('**Read the data carefully.**')
    st.caption(
        'Language share requires an observed primary-language count and a '
        'complete, positive county denominator. Suppressed or absent values '
        'remain unavailable. Population comparisons do not measure interpreter '
        'demand, provider capacity, or proven service shortages.'
    )
    st.caption(
        f"Source: {metadata['source']['publisher']} · {metadata['source']['file']} · "
        f"{metadata['source']['first_month']} through {metadata['source']['last_month']}"
    )


def running_in_streamlit():
    """Return true only when Streamlit is executing this file as an app."""
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
    except ImportError:
        return False
    return get_script_run_ctx(suppress_warning=True) is not None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8050)
    args = parser.parse_args()
    started = time.perf_counter()
    try:
        load_dataset()
        load_geometry()
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f'Cannot start dashboard: {error}\nCheck the canonical CSV and data/california_counties.geojson.\n')
    server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(Application()))
    print(f'Medi-Cal dashboard: http://127.0.0.1:{args.port} (validated startup {time.perf_counter()-started:.2f}s)', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    if running_in_streamlit():
        streamlit_main()
    else:
        main()
