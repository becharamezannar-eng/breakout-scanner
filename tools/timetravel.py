"""Run a module's self-test with the clock moved: python timetravel.py 2027-03-15T14:00 -m intel selftest"""
import datetime as _d, sys, runpy, time as _t
import pandas as pd, numpy, requests, yaml, lxml.html  # load C extensions with the real clock classes
target = _d.datetime.fromisoformat(sys.argv[1]).replace(tzinfo=_d.timezone.utc)
offset = (target - _d.datetime.now(_d.timezone.utc)).total_seconds()
_real_dt, _real_date = _d.datetime, _d.date

class _Meta(type):
    def __instancecheck__(cls, obj): return isinstance(obj, _real_dt)
class FakeDT(_real_dt, metaclass=_Meta):
    @classmethod
    def now(cls, tz=None): return _real_dt.now(tz) + _d.timedelta(seconds=offset)
    @classmethod
    def utcnow(cls): return _real_dt.utcnow() + _d.timedelta(seconds=offset)
    @classmethod
    def today(cls): return cls.now()
class _MetaD(type):
    def __instancecheck__(cls, obj): return isinstance(obj, _real_date)
class FakeDate(_real_date, metaclass=_MetaD):
    @classmethod
    def today(cls): return (_real_dt.now() + _d.timedelta(seconds=offset)).date()
_d.datetime, _d.date = FakeDT, FakeDate
_pn = pd.Timestamp.now
pd.Timestamp.now = classmethod(lambda cls, tz=None: _pn(tz) + pd.Timedelta(seconds=offset))
_ptd = pd.Timestamp.today
pd.Timestamp.today = classmethod(lambda cls, tz=None: _ptd(tz) + pd.Timedelta(seconds=offset))
sys.path.insert(0, ".")
args = sys.argv[2:]
if args[0] == "-m":
    sys.argv = [args[1]] + args[2:]; runpy.run_module(args[1], run_name="__main__", alter_sys=True)
else:
    sys.argv = args; runpy.run_path(args[0], run_name="__main__")
