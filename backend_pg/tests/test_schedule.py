from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest import TestCase

from backend_pg.engines.schedule import Stage, Window, cash_trough, construct, verify


class ScheduleTests(TestCase):
    def test_passive_dependency_and_independent_checker(self):
        now=datetime(2026,12,9,9,tzinfo=timezone.utc)
        hour=timedelta(hours=1)
        stages=[Stage("cut",None,hour,timedelta(),True,"cut"),
                Stage("dry","cut",hour,timedelta(),False,None),
                Stage("finish","dry",hour,timedelta(),True,"finish")]
        windows=[Window(1,"today",now,now+4*hour,2*hour,frozenset({"cut","finish"}))]
        slots=construct(stages,windows,{},now,now+4*hour)
        self.assertEqual(slots[-1].ends,now+3*hour)
        self.assertTrue(verify(stages,windows,{},now,now+4*hour,slots))
        self.assertFalse(verify(stages,windows,{},now,now+4*hour,
                                [*slots[:-1],replace(slots[-1],starts=now,ends=now+hour)]))
        self.assertIsNone(construct(stages,windows,{1:[(now,now+4*hour)]},now,now+4*hour))

    def test_cash_intraday_conservative(self):
        now=datetime(2026,12,9,9,tzinfo=timezone.utc)
        self.assertEqual(cash_trough(Decimal(10000),[
            (now+timedelta(hours=1),Decimal(60000)),(now,Decimal(-40000))]),-30000)
        self.assertIsNone(cash_trough(None,[]))
