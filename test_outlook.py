import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
import radar


class OutlookTests(unittest.TestCase):
    def test_sparse(self):
        for series in [{0:[100]*3}, {0:[100]*3,7:[50]*2}, {7:[100]*5},
                       {0:[100]*2+[1000],7:[90]*3}]:
            self.assertIsNone(radar.outlook(series))

    def test_decline(self):
        m=radar.outlook({0:[90]*3,7:[100]*3,30:[120]*3,90:[150]*3})
        self.assertEqual(m['changes'],{7:-10,30:-25,90:-40})
        self.assertEqual(m['risk'],'Высокий')
        self.assertEqual(m['forecast'],84.78)
        self.assertEqual(m['curve'][0],[90,150])
        self.assertIsNone(m['season'])

    def test_season(self):
        s={0:[100]*3,7:[100]*3,365:[100]*3,351:[120]*3}
        self.assertIsNone(radar.outlook(s)['season'])
        self.assertEqual(radar.outlook(s)['forecast'],100)
        s.update({730:[100]*3,716:[120]*3})
        self.assertEqual(radar.outlook(s)['forecast'],105)
        self.assertEqual(radar.outlook({0:[200]*3,7:[50]*3})['forecast'],230)

    def test_daily(self):
        rows={str(i):dict(id=str(i),title='Apple iPhone Pro 12',category='mobile',price=100,
                          checked=0,status='unknown',posted=0,sources=['mkt_test'])
              for i in range(4)}
        start=1800000000
        with TemporaryDirectory() as tmp, patch.object(radar,'DB',Path(tmp)/'test.db'), \
             patch.object(radar.market,'PATH',Path(tmp)/'absent'), \
             patch.object(radar,'collect',return_value=(rows,{})), \
             patch.object(radar.time,'time',return_value=start) as clock:
            radar.dashboard()
            radar.dashboard()
            clock.return_value+=7*radar.DAY
            self.assertFalse(any(c['market'] for c in radar.dashboard()['cards']))
            for i in ('1','2','3'):
                rows[i].update(status='active',checked=clock.return_value,price=110)
            values={r['id']:r['market'] for r in radar.dashboard()['cards']}
            self.assertEqual(values['0']['changes'],{7:10})
            self.assertIsNone(values['1'])
