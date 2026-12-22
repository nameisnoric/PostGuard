import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.ui.pages import monitoring_page
from app.ui.pages.monitoring_page import (
    DETECTION_FRAME_INTERVAL,
    MonitoringPage,
)
from app.ui.pages.session_summary_page import SessionSummaryPage


def _page_state():
    return SimpleNamespace(
        detection_processing_ms=[],
        detection_interval_seconds=[],
        last_detection_monotonic=None,
    )


class DetectionPerformanceSummaryTests(unittest.TestCase):

    def _record_at(self, state, times):
        for value in times:
            with patch.object(
                monitoring_page.time, "monotonic", return_value=value
            ):
                MonitoringPage._record_detection_interval(state)

    def test_rate_from_intervals(self):
        state = _page_state()
        self._record_at(state, [10.0, 10.1, 10.2, 10.3])
        state.detection_processing_ms = [50.0, 60.0, 70.0]

        result = MonitoringPage.build_performance_summary(state)

        self.assertAlmostEqual(result["detection_rate_hz"], 10.0)
        self.assertAlmostEqual(result["detection_processing_ms_mean"], 60.0)
        self.assertAlmostEqual(result["detection_processing_ms_p95"], 69.0)
        self.assertEqual(
            result["detection_frame_interval"], DETECTION_FRAME_INTERVAL
        )

    def test_pause_gap_is_excluded(self):
        state = _page_state()
        self._record_at(state, [0.0, 0.1, 30.0, 30.1])

        result = MonitoringPage.build_performance_summary(state)

        self.assertEqual(len(state.detection_interval_seconds), 2)
        self.assertAlmostEqual(result["detection_rate_hz"], 10.0)

    def test_no_samples_gives_none(self):
        result = MonitoringPage.build_performance_summary(_page_state())

        self.assertIsNone(result["detection_rate_hz"])
        self.assertIsNone(result["detection_processing_ms_mean"])
        self.assertIsNone(result["detection_processing_ms_p95"])

    def test_summary_text(self):
        self.assertEqual(
            SessionSummaryPage.format_detection_rate(
                {
                    "detection_rate_hz": 14.62,
                    "detection_processing_ms_mean": 57.4,
                }
            ),
            "ความเร็วตรวจจับ: 14.6 ครั้ง/วินาที (ประมวลผล 57 ms/ครั้ง)",
        )
        self.assertEqual(
            SessionSummaryPage.format_detection_rate({}),
            "ความเร็วตรวจจับ: N/A",
        )


if __name__ == "__main__":
    unittest.main()
