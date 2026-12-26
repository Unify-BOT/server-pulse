"""Repeatable local fixture benchmark. No real metrics; no listener."""
import datetime as dt
import statistics
import sys
import timeit
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server_pulse import FixtureCollector, Monitor


class TimedFixture(FixtureCollector):
    def collect(self):
        sample = super().collect()
        sample["timestamp"] = (dt.datetime.now(dt.timezone.utc)
                               - dt.timedelta(seconds=(3600-self.index)*5)).isoformat(timespec="seconds")
        return sample


def main():
    monitor = Monitor(TimedFixture(), 5, 3600, 80, 95, "fixture")
    for _ in range(3600):
        monitor.sample()
    for period, count in [(1, 500), (15, 500), (1440, 250)]:
        runs = timeit.repeat(lambda: monitor.data(period), number=count, repeat=5)
        print(f"{period:4} 分 | {len(monitor.data(period)['history']):4} 件 | "
              f"{statistics.median(runs)/count*1e6:8.2f} マイクロ秒/回")
    runs = timeit.repeat(monitor.is_stale, number=10000, repeat=5)
    print(f"収集状態確認 | {statistics.median(runs)/10000*1e6:.2f} us/call")


if __name__ == "__main__":
    main()
