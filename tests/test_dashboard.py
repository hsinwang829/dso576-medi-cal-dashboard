"""Verify the actual dashboard API against the canonical analysis contract."""
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlencode

import pandas as pd

import dashboard
import medi_cal_analysis as analysis
from medi_cal_analysis.data import CALIFORNIA_COUNTIES


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = dashboard.Application()

    def get(self, route, **filters):
        status, mime, body = self.app.response(route + ('?' + urlencode(filters) if filters else ''))
        self.assertEqual(status, 200, body)
        self.assertEqual(mime, 'application/json')
        return json.loads(body)

    def test_comparison_matches_audited_arithmetic_and_coverage(self):
        view = self.get('/api/comparison', month='2026-09', language='spanish')
        self.assertEqual(len(view['counties']), 58)
        self.assertEqual({row['county'] for row in view['counties']}, set(CALIFORNIA_COUNTIES))
        la = next(row for row in view['counties'] if row['county'] == 'Los Angeles')
        self.assertEqual(la['selected_language_count'], 1129822)
        self.assertEqual(la['county_total_eligibles'], 3639204)
        self.assertAlmostEqual(la['language_share'], 1129822/3639204, places=12)
        self.assertEqual(la['status'], 'P')
        self.assertEqual(la['date_of_data'], '2026-09-10')
        self.assertEqual(view['overview']['observed_language_count'], 3505796)
        self.assertEqual(view['overview']['language_count_available_counties'], 56)
        self.assertIsNone(view['overview']['selected_language_count'])
        self.assertIsNone(view['overview']['language_share'])
        with analysis.DEFAULT_DATA_PATH.open(newline='') as source:
            published = [
                row for row in csv.DictReader(source)
                if row['month_of_eligibility'] == '2026-09'
                and row['language__spanish'] != ''
                and row['county_total_is_complete'] == 'True'
                and float(row['county_total_eligibles']) > 0
            ]
        expected = sum(float(row['language__spanish']) for row in published)
        expected /= sum(float(row['county_total_eligibles']) for row in published)
        self.assertAlmostEqual(view['overview']['matched_county_language_share'], expected, places=12)
        self.assertEqual([r['county'] for r in view['counties'][-2:]], ['Alpine','Mono'])
        self.assertTrue(all(r['rank'] is None for r in view['counties'][-2:]))

    def test_county_language_change_preserves_demographic_context(self):
        views = [self.get('/api/county', month='2026-09', language=language, county='Los Angeles') for language in ('spanish','mandarin')]
        self.assertEqual(views[0]['age_sex'], views[1]['age_sex'])
        self.assertEqual(views[0]['race_ethnicity'], views[1]['race_ethnicity'])
        self.assertEqual(views[1]['county']['selected_language_count'], 49336)
        self.assertEqual(len(views[0]['age_sex']), 8)
        self.assertEqual(len(views[0]['race_ethnicity']), 6)
        self.assertEqual(len(views[0]['trend']), 201)
        selected = next(row for row in views[0]['trend'] if row['month_of_eligibility']=='2026-09')
        self.assertEqual(selected['selected_language_count'], views[0]['county']['selected_language_count'])

    def test_unavailable_county_is_retained_without_inferred_zero(self):
        view = self.get('/api/county', month='2026-09', language='spanish', county='Alpine')
        self.assertIsNone(view['county']['selected_language_count'])
        self.assertIsNone(view['county']['language_share'])
        self.assertEqual(view['county']['language_share_unavailable_reason'], 'missing_language_count')
        self.assertTrue(any(row['eligible_count'] is None for row in view['race_ethnicity']))

    def test_observed_count_with_incomplete_denominator_withholds_share(self):
        view = self.get('/api/county', month='2022-05', language='spanish', county='Alpine')
        self.assertEqual(view['county']['selected_language_count'], 12)
        self.assertIsNone(view['county']['county_total_eligibles'])
        self.assertIsNone(view['county']['language_share'])
        self.assertEqual(view['county']['language_share_unavailable_reason'], 'incomplete_county_total')

    def test_all_unavailable_keeps_all_counties_and_null_subtotal(self):
        view = self.get('/api/comparison', month='2026-09', language='unknown')
        self.assertEqual(len(view['counties']),58)
        self.assertEqual(view['overview']['language_count_available_counties'],0)
        self.assertIsNone(view['overview']['observed_language_count'])
        self.assertIsNone(view['overview']['matched_county_language_share'])
        self.assertTrue(all(row['selected_language_count'] is None and row['language_share'] is None and row['rank'] is None for row in view['counties']))

    def test_metadata_has_pinned_provenance_and_distinct_labels(self):
        value = self.get('/api/metadata')
        self.assertEqual(value['defaults']['month'], '2026-09')
        self.assertEqual(value['source']['sha256'], '8bd21b92046753bee440ef290192b8b260fb317953e2e2fca553ff2e3f46d803')
        labels = {row['id']:row['label'] for row in value['languages']}
        self.assertEqual(labels['asl'],'ASL')
        self.assertEqual(labels['missing_unknown'],'Missing/Unknown')
        self.assertEqual(labels['unknown'],'Unknown')

    def test_geojson_matches_canonical_keys_and_has_real_ca_polygons(self):
        geometry = self.get('/api/geometry')
        self.assertEqual(len(geometry['features']), 58)
        self.assertEqual({f['properties']['county'] for f in geometry['features']}, set(CALIFORNIA_COUNTIES))
        def check(coordinates):
            if isinstance(coordinates[0], (float,int)):
                self.assertTrue(-125 < coordinates[0] < -113)
                self.assertTrue(32 < coordinates[1] < 43)
            else:
                for part in coordinates:
                    check(part)
        for feature in geometry['features']:
            check(feature['geometry']['coordinates'])
        self.assertIn('census.gov', geometry['source'])

    def test_csv_includes_all_counties_nulls_denominators_and_provenance(self):
        status, mime, body = self.app.response('/api/export.csv?month=2026-09&language=spanish')
        self.assertEqual((status,mime),(200,'text/csv'))
        rows = list(csv.DictReader(io.StringIO(body.decode('utf-8-sig'))))
        self.assertEqual(len(rows),58)
        alpine = next(row for row in rows if row['county']=='Alpine')
        self.assertEqual(alpine['selected_language_count'],'')
        self.assertEqual(alpine['language_share'],'')
        la = next(row for row in rows if row['county']=='Los Angeles')
        self.assertEqual(float(la['county_total_eligibles']),3639204)
        self.assertEqual(la['source_sha256'],self.get('/api/metadata')['source']['sha256'])

    def test_invalid_selections_fail_without_silently_changing_filters(self):
        for target in ('/api/comparison?month=2026-99&language=spanish',
                       '/api/comparison?month=2026-09&language=invalid',
                       '/api/comparison?month=2026-09&month=2026-08&language=spanish',
                       '/api/county?month=2026-09&language=spanish&county=STATEWIDE',
                       '/api/county?month=2026-09&language=spanish',
                       '/api/comparison?month=2026-09&language='):
            with self.subTest(target=target):
                status,mime,body = self.app.response(target)
                self.assertEqual(status,400)
                self.assertIn('error',json.loads(body))
        self.assertEqual(self.app.response('/raw/by-primary-language-certified-eligibles.csv')[0],404)
        self.assertEqual(self.app.response('/../../.git/config')[0],404)

    def test_filtered_payloads_replace_full_raw_download(self):
        for route in ('/api/metadata','/api/comparison?month=2026-09&language=spanish', '/api/county?month=2026-09&language=spanish&county=Los+Angeles'):
            self.assertLess(len(self.app.response(route)[2]),100000)
        self.assertLess(len(self.app.response('/api/geometry')[2]),500000)

    def test_changed_dataset_file_invalidates_cached_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'snapshot.csv'
            path.write_bytes(analysis.DEFAULT_DATA_PATH.read_bytes())
            first=dashboard.load_dataset(path)
            self.assertIs(first,dashboard.load_dataset(path))
            frame=first.data.copy()
            match=frame['month_of_eligibility'].eq('2026-09') & frame['county'].eq('Los Angeles')
            frame.loc[match,'language__spanish']=1129821
            frame.to_csv(path,index=False)
            second=dashboard.load_dataset(path)
            self.assertIsNot(first,second)
            self.assertNotEqual(first.source['sha256'],second.source['sha256'])
            la=next(row for row in second.comparison('2026-09','spanish')['counties'] if row['county']=='Los Angeles')
            self.assertEqual(la['selected_language_count'],1129821)

    def test_incomplete_county_grid_fails_before_rendering(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'incomplete.csv'
            dashboard.load_dataset().data.iloc[1:].to_csv(path, index=False)
            with self.assertRaisesRegex(ValueError, 'all 58 county rows'):
                dashboard.load_dataset(path)

    def test_streamlit_entrypoint_renders_without_starting_a_second_server(self):
        from streamlit.testing.v1 import AppTest

        entrypoint = Path(__file__).resolve().parents[1] / 'dashboard.py'
        app = AppTest.from_file(str(entrypoint), default_timeout=60).run()
        self.assertFalse(app.exception, [error.value for error in app.exception])
        self.assertEqual(app.title[0].value, 'Medi-Cal language-access planning')
        self.assertEqual(
            [(control.label, control.value) for control in app.selectbox],
            [('Eligibility month', '2026-09'),
             ('Primary language', {'id': 'spanish', 'label': 'Spanish'}),
             ('Selected county', 'Los Angeles')],
        )
        self.assertEqual(len(app.dataframe[0].value), 58)
        self.assertEqual(
            [element.value for element in app.subheader],
            ['Statewide coverage', 'Explore California', 'Los Angeles County',
             'Compare all counties', 'Compare languages in Los Angeles County',
             'All Medi-Cal eligibles in this county'],
        )
        snapshot = app.dataframe[1].value.set_index('Language')
        self.assertEqual(snapshot.loc['Mandarin', 'Eligible count'], '49,336')
        self.assertEqual(snapshot.loc['Spanish', 'Share of county eligibles'], '31.0%')
        self.assertIn('Share in reporting counties', [metric.label for metric in app.metric])
        self.assertEqual(len(app.get('download_button')), 1)
        coverage = next(panel for panel in app.expander if panel.label.startswith('Coverage details'))
        self.assertIn('2 counties excluded', coverage.label)
        self.assertEqual([item.value for item in coverage.markdown], [
            '**Language count is suppressed or absent** (2)', 'Alpine, Mono',
        ])

        app.selectbox[1].set_value({'id': 'mandarin', 'label': 'Mandarin'}).run()
        self.assertFalse(app.exception, [error.value for error in app.exception])
        self.assertEqual(app.multiselect[0].value, ['vietnamese'])
        app.multiselect[0].set_value(['spanish']).run()
        app.selectbox[0].set_value('2022-05')
        app.selectbox[2].set_value('Alpine').run()
        self.assertFalse(app.exception, [error.value for error in app.exception])
        snapshot = app.dataframe[1].value.set_index('Language')
        self.assertEqual(snapshot.loc['Spanish', 'Eligible count'], '12')
        self.assertEqual(snapshot.loc['Spanish', 'Share of county eligibles'], 'Unavailable')
        self.assertEqual(snapshot.loc['Spanish', 'Availability'], 'County total is incomplete')
        app.selectbox[1].set_value({'id': 'spanish', 'label': 'Spanish'}).run()
        coverage = next(panel for panel in app.expander if panel.label.startswith('Coverage details'))
        self.assertIn('1 county excluded', coverage.label)
        self.assertEqual([item.value for item in coverage.markdown], [
            '**County total is incomplete** (1)', 'Alpine',
        ])

        app.selectbox[0].set_value('2026-09')
        app.selectbox[1].set_value({'id': 'unknown', 'label': 'Unknown'}).run()
        self.assertFalse(app.exception, [error.value for error in app.exception])
        coverage = next(panel for panel in app.expander if panel.label.startswith('Coverage details'))
        self.assertIn('58 counties excluded', coverage.label)
        self.assertEqual([item.value for item in coverage.markdown], [
            '**Language count is suppressed or absent** (58)', 'All 58 counties.',
        ])
        self.assertEqual(next(metric.value for metric in app.metric if metric.label == 'Share in reporting counties'),
                         'Unavailable')

    def test_language_trend_uses_each_months_total_and_preserves_gaps(self):
        data = dashboard.load_dataset().data
        trend = analysis.get_county_language_trend(data, 'Alpine', 'spanish').set_index('month_of_eligibility')
        self.assertEqual(trend.loc['2022-05', 'selected_language_count'], 12)
        self.assertTrue(pd.isna(trend.loc['2022-05', 'language_share']))
        self.assertTrue(pd.isna(trend.loc['2026-09', 'selected_language_count']))
        la = analysis.get_county_language_trend(data, 'Los Angeles', 'mandarin').set_index('month_of_eligibility')
        self.assertAlmostEqual(la.loc['2026-09', 'language_share'], 49336 / 3639204)

    def test_streamlit_map_payload_uses_json_null_not_nan(self):
        comparison = dashboard.load_dataset().comparison('2026-09', 'mandarin')
        features = dashboard.streamlit_map_features(
            dashboard.load_geometry(), comparison['counties']
        )
        json.dumps(features, allow_nan=False)
        unavailable = [
            feature for feature in features
            if feature['selected_language_count'] is None
        ]
        self.assertTrue(unavailable)
        self.assertTrue(all(feature['language_share'] is None for feature in unavailable))


if __name__ == '__main__':
    unittest.main()
