"""Desktop orchestration tests; camera/detection and API responses are simulated."""

import os
import unittest
from contextlib import ExitStack, redirect_stdout
from io import StringIO
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtWidgets import QApplication, QSizePolicy, QMessageBox
from PySide6.QtGui import QCloseEvent
from PySide6.QtTest import QTest
from app.core.token_store import TokenStore
from app.services.api_client import APIClient
from app.services.personal_baseline_service import (
    PersonalBaselineCollector,
    PersonalBaselineConfig,
)
from app.ui.windows.main_window import MainWindow
from app.ui.pages.monitoring_page import DETECTION_FRAME_INTERVAL
from app.vision.camera_setup.camera_reference_contract import (
    ROLL_CORRECTION_USER_CONFIRMED,
    lock_camera_reference,
)


def response(data, status=200):
    return Mock(ok=status < 400, status_code=status, json=lambda: data, text="test")


class DesktopWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(redirect_stdout(StringIO()))
        for method in ("information", "warning", "critical"):
            self.stack.enter_context(
                patch(
                    "PySide6.QtWidgets.QMessageBox." + method
                )
            )
        self.camera = dict(camera_id=1, device_index=0, camera_name="Test", resolution_width=640, resolution_height=360)
        self.baseline = dict(
            baseline_id=2,
            camera_id=1,
            shoulder_angle=1.0,
            lateral_tilt_baseline=2.0,
            # Resolution Compatibility contract:
            # Monitoring must use the same actual frame resolution
            # that was stored when the Personal Baseline was created.
            camera_frame_width=640,
            camera_frame_height=360,
        )
        self.camera_reference = {
            "status": "VALID",
            "frame_width": 640,
            "frame_height": 360,
            "card_width_px": 300,
            "card_height_px": 189,
            "scale_x": 3.50,
            "scale_y": 3.50,
            "scale_avg": 3.50,
            "card_roll_deg": 0.5,
            "horizontal_perspective": 0.02,
            "vertical_perspective": 0.03,
            "captured_at": "2026-10-15T12:00:00+00:00",
        }
        # Helper-based monitoring tests skip the interactive Camera Setup page.
        # Give those tests a separately locked Camera Reference that matches
        # the production camera-reference-v2 contract. Keep self.camera raw so
        # the full Preview -> Camera Setup -> Baseline -> Monitoring test still
        # exercises the real locking flow.
        self.monitoring_camera = self.camera.copy()
        self.monitoring_camera["camera_calibration"] = lock_camera_reference(
            self.monitoring_camera,
            self.camera_reference,
            roll_correction_deg=0.0,
            roll_correction_source=ROLL_CORRECTION_USER_CONFIRMED,
        )
        self.result = dict(
            contract_version="1.0",
            timestamp=1.0,
            context={
                "state": "VALID",
                "reason": "OK",
                "allow_posture_evaluation": True,
            },
            features={
                "shoulder_tilt": {
                    "valid": True, "value": 1.0, "unit": "deg",
                    "reason": "OK", "status": "validated_prototype",
                },
                "neck_lateral_tilt": {
                    "valid": True, "value": 2.0, "unit": "deg",
                    "reason": "OK", "status": "validated_prototype",
                },
                "neck_flexion": {
                    "valid": True, "value": 3.0, "unit": "deg",
                    "reason": "OK", "status": "validated_prototype",
                },
                "eye_distance": {
                    "valid": True, "value": 70.0, "unit": "px",
                    "reason": "OK", "status": "validated_prototype",
                },
            },
            pose_points={},
            face_detected=True,
            shoulder_tilt=1.0,
            neck_lateral_tilt={"neck_tilt": 2.0},
            neck_flexion=3.0,
            eye_distance=70.0,
        )
        self.capture = Mock()
        self.capture.isOpened.return_value = True
        self.capture.read.return_value = (True, np.zeros((360, 640, 3), dtype=np.uint8))
        self.stack.enter_context(patch("cv2.VideoCapture", return_value=self.capture))
        for module in ("baseline_page", "camera_preview_page", "monitoring_page"):
            detector = self.stack.enter_context(patch(f"app.ui.pages.{module}.DetectionService"))
            detector.return_value.process_frame.return_value = self.result
        self.stack.enter_context(patch.object(APIClient, "get_cameras", return_value=response([])))
        self.stack.enter_context(patch.object(APIClient, "get_sessions", return_value=response([])))
        self.stack.enter_context(patch.object(APIClient, "create_camera", return_value=response(self.camera, 201)))
        self.create_baseline = self.stack.enter_context(
            patch.object(
                APIClient,
                "create_personal_baseline",
                return_value=response(self.baseline, 201),
            )
        )
        self.stack.enter_context(patch.object(APIClient, "get", return_value=response(self.baseline)))
        self.stack.enter_context(patch.object(APIClient, "get_session_alerts", return_value=response([])))
        self.user_settings = {
            "notifications_enabled": True,
            "sound_enabled": True,
            "sound_volume": 70,
            "reminder_interval_minutes": 5,
        }
        self.stack.enter_context(patch.object(
            APIClient, "get_settings", return_value=response(self.user_settings)
        ))
        self.privacy_consent = self.stack.enter_context(patch.object(
            APIClient,
            "get_privacy_consent",
            return_value=response({
                "notice_version": "2026-10-20",
                "accepted_version": "2026-10-20",
                "accepted_at": "2026-10-20T00:00:00+00:00",
                "withdrawn_at": None,
                "has_current_consent": True,
            }),
        ))
        self.update_profile = self.stack.enter_context(patch.object(
            APIClient,
            "update_profile",
            return_value=response({
                "username": "newname",
                "full_name": "New Name",
                "avatar_path": None,
            }),
        ))
        self.start = self.stack.enter_context(patch.object(APIClient, "start_session", return_value=response({"session_id": 3, "status": "RUNNING"}, 201)))
        self.end = self.stack.enter_context(patch.object(APIClient, "end_session", return_value=response({"session_id": 3, "status": "COMPLETED", "total_duration": 100})))
        self.save = self.stack.enter_context(patch.object(APIClient, "post", return_value=response({"session_id": 3}, 201)))

        self.find_unclosed_sessions = (
            self.stack.enter_context(
                patch(
                    "app.ui.windows.main_window.find_unclosed_sessions",
                    return_value=[],
                )
            )
        )

        self.window = MainWindow({"username": "test"})
        self.stack.enter_context(patch.object(self.window.dashboard_page, "refresh"))
        self.window.show()
        self.addCleanup(self.cleanup_window)

    def cleanup_window(self):
        self.end.return_value = response({"session_id": 3, "status": "COMPLETED"})
        self.window.monitoring_page.stop_monitoring()
        self.window.baseline_page.stop_camera_preview()
        self.window.camera_preview_page.stop_preview()
        self.window.camera_calibration_page.stop_camera()
        self.window._exit_ready = True
        self.window.close()
        self.window.deleteLater()

    def start_monitoring(self):
        self.window.show_monitoring_page(self.monitoring_camera, 2)
        self.assertEqual(self.window.monitoring_page.session_id, 3)

    def test_detected_camera_selection_opens_preview(self):
        setup = self.window.camera_setup_page
        setup.detected_cameras = [self.camera]
        setup.camera_list.clear()
        setup.camera_list.addItem("Test (640x360)")
        setup.camera_list.setEnabled(True)
        setup.camera_list.setCurrentRow(0)

        setup.handle_continue()

        self.assertIs(
            self.window.pages.currentWidget(),
            self.window.camera_preview_page,
        )
        self.assertEqual(
            self.window.camera_preview_page.selected_camera,
            self.camera,
        )

    def test_camera_previews_are_bounded_and_alerts_live_in_history(self):
        preview = self.window.camera_preview_page.preview_label
        baseline = self.window.baseline_page.preview_label
        monitor = self.window.monitoring_page.preview_label
        calibration = self.window.camera_calibration_page.preview_label

        self.assertEqual(
            preview.sizePolicy().horizontalPolicy(),
            QSizePolicy.Policy.Ignored,
        )
        self.assertEqual(preview.maximumWidth(), 960)
        self.assertEqual(baseline.maximumWidth(), 720)
        self.assertEqual(calibration.maximumWidth(), 820)
        self.assertGreaterEqual(
            monitor.size().width(),
            480,
        )

        self.assertLessEqual(
            monitor.size().width(),
            960,
        )
        self.assertGreaterEqual(
            monitor.size().height(),
            270,
        )

        self.assertLessEqual(
            monitor.size().height(),
            540,
        )
        self.assertEqual(
            self.window.history_page.alert_history_button.text(),
            "การแจ้งเตือนทั้งหมด",
        )
        self.assertFalse(hasattr(self.window, "alert_history_button"))

    def test_camera_preview_is_horizontally_centered_after_frame_resize(self):
        self.window.show_camera_preview(self.camera)
        self.window.camera_preview_page.update_frame()
        self.app.processEvents()

        page = self.window.camera_preview_page
        preview_center = page.preview_label.mapTo(page, page.preview_label.rect().center()).x()
        self.assertLessEqual(abs(preview_center - page.rect().center().x()), 2)

    def test_main_window_uses_centered_resizable_desktop_size(self):
        self.assertEqual(self.window.width(), 1280)
        self.assertEqual(self.window.height(), 800)
        self.assertEqual(self.window.minimumWidth(), 980)
        self.assertEqual(self.window.minimumHeight(), 680)
        self.assertGreater(self.window.maximumWidth(), self.window.width())
        self.assertGreater(self.window.maximumHeight(), self.window.height())

    def test_profile_menu_opens_profile_and_updates_account_initials(self):
        self.window.profile_action.trigger()
        self.assertIs(self.window.pages.currentWidget(), self.window.profile_page)
        self.window.profile_page.first_name_input.setText("New")
        self.window.profile_page.last_name_input.setText("Name")
        self.window.profile_page.username_input.setText("newname")
        self.window.profile_page.save_changes()
        self.assertEqual(self.window.user_data["full_name"], "New Name")
        self.assertEqual(self.window.user_data["username"], "newname")
        self.assertEqual(self.window.account_button.text(), "NN")

    def test_settings_menu_loads_persisted_alert_preferences(self):
        self.window.settings_action.trigger()
        self.assertIs(self.window.pages.currentWidget(), self.window.settings_page)
        self.assertEqual(self.window.settings_page.volume_slider.value(), 70)
        self.assertEqual(
            self.window.monitoring_page.sound_player.settings,
            self.user_settings,
        )

    def test_monitor_requires_current_privacy_consent(self):
        self.privacy_consent.return_value = response({
            "notice_version": "2026-10-20",
            "accepted_version": None,
            "accepted_at": None,
            "withdrawn_at": None,
            "has_current_consent": False,
        })
        with patch(
            "app.ui.windows.main_window.PrivacyNoticeDialog.exec",
            return_value=0,
        ):
            self.window.show_monitor()

        self.assertIs(self.window.pages.currentWidget(), self.window.dashboard_page)

    def test_account_deletion_logs_out_after_backend_confirmation(self):
        TokenStore.set_token("test-token")
        deletion = response({
            "account_status": "PENDING_DELETION",
            "deletion_scheduled_for": "2026-10-29T12:00:00+00:00",
        })
        with patch.object(
            APIClient, "request_account_deletion", return_value=deletion
        ) as request_deletion, patch("app.ui.windows.login_window.LoginWindow") as login:
            self.window.delete_account()

        request_deletion.assert_called_once_with()
        self.assertIsNone(TokenStore.get_token())
        login.return_value.show.assert_called_once_with()

    def test_preview_calibrate_save_monitor_pause_stop_summary(self):
        self.window.show_monitor()
        self.window.show_camera_preview(self.camera)
        self.window.camera_preview_page.handle_continue()
        camera_preparation = self.window.camera_calibration_page
        self.assertIs(self.window.pages.currentWidget(), camera_preparation)
        self.assertFalse(camera_preparation.continue_button.isEnabled())
        locked_reference = lock_camera_reference(
            camera_preparation.selected_camera,
            self.camera_reference,
            roll_correction_deg=0.0,
            roll_correction_source=ROLL_CORRECTION_USER_CONFIRMED,
        )

        camera_preparation._complete_preparation(
            locked_reference
        )

        camera_preparation.handle_continue()
        baseline = self.window.baseline_page
        self.assertIs(self.window.pages.currentWidget(), baseline)
        self.assertEqual(
            baseline.selected_camera["camera_calibration"]["scale_avg"], 3.50
        )
        clock_value = [0.0]

        def fake_clock():
            clock_value[0] += 0.01
            return clock_value[0]

        baseline.baseline_collector = PersonalBaselineCollector(
            PersonalBaselineConfig(
                target_samples=30,
                min_calibration_seconds=0.1,
                max_calibration_seconds=5.0,
            ),
            monotonic_fn=fake_clock,
        )
        baseline.start_calibration()
        for _ in range(30):
            baseline.collect_calibration_sample(self.result)
        self.assertTrue(baseline.calibration_dialog.isVisible())
        baseline.calibration_dialog.accept()
        self.assertEqual(baseline.baseline_result["sample_count"], 30)
        self.assertEqual(baseline.baseline_result["neck_flexion"], 3.0)
        self.assertEqual(baseline.baseline_result["eye_distance"], 70.0)
        self.assertFalse(baseline.monitor_button.isEnabled())
        self.assertTrue(baseline.save_button.isEnabled())
        baseline.save_baseline()
        self.assertEqual(baseline.saved_baseline_id, 2)
        self.assertTrue(baseline.monitor_button.isEnabled())
        self.assertTrue(baseline.saved_dialog.isVisible())
        baseline.saved_dialog.accept()
        baseline.handle_start_monitoring()
        monitor = self.window.monitoring_page

        self.assertIs(self.window.pages.currentWidget(), monitor)
        for _ in range(10):
            monitor.update_frame()
        self.assertEqual(monitor.detection_count, 10 // DETECTION_FRAME_INTERVAL)
        with patch.object(APIClient, "pause_session", return_value=response({"session_id": 3, "status": "PAUSED", "pause_count": 1})):
            monitor.handle_pause_resume()
        self.assertTrue(monitor.is_paused)
        self.assertFalse(monitor.timer.isActive())
        with patch.object(APIClient, "resume_session", return_value=response({"session_id": 3, "status": "RUNNING", "paused_duration": 5})):
            monitor.handle_pause_resume()
        self.assertFalse(monitor.is_paused)
        self.assertTrue(monitor.timer.isActive())
        self.start.assert_called_once()
        monitor.handle_stop()
        summary_page = self.window.session_summary_page
        self.assertIs(self.window.pages.currentWidget(), summary_page)
        self.assertEqual(summary_page.current_summary["summary_save_status"], "SAVED")
        self.assertEqual(summary_page.current_summary["detection_count"], 10 // DETECTION_FRAME_INTERVAL)
        self.assertTrue(summary_page.save_group.isHidden())
        self.assertEqual(monitor.stop_button.text(), "จบการตรวจจับ")
        self.assertEqual(self.save.call_args.args[1]["average_neck"], 2.0)
        baseline_payload = self.create_baseline.call_args.kwargs["measurements"]
        self.assertEqual(baseline_payload["camera_scale_avg"], 3.50)
        self.assertEqual(baseline_payload["neck_flexion_baseline"], 3.0)
        self.assertEqual(baseline_payload["ipd_baseline"], 70.0)
        self.assertEqual(baseline_payload["baseline_status"], "SUCCESS")
        self.assertEqual(baseline_payload["confirmation_status"], "CONFIRMED")
        self.assertEqual(baseline_payload["baseline_sample_count"], 30)
        self.assertEqual(baseline_payload["baseline_valid_ratio"], 1.0)
        self.assertEqual(
            baseline_payload["camera_calibrated_at"],
            "2026-10-15T12:00:00+00:00",
        )
        self.assertIsNone(monitor.capture)
        self.assertFalse(monitor.timer.isActive())

    def test_camera_preparation_completion_notifies_only_once(self):
        page = self.window.camera_calibration_page
        with patch(
            "app.ui.pages.camera_calibration_page.QMessageBox.information"
        ) as information:
            page._complete_preparation(self.camera_reference)
            page._complete_preparation(self.camera_reference)

        self.assertTrue(page.continue_button.isEnabled())
        self.assertEqual(page.calibration_reference, self.camera_reference)
        information.assert_called_once()

    def test_experimental_threshold_requires_explicit_enable(self):
        monitor = self.window.monitoring_page
        self.assertEqual(monitor.neck_threshold_spin.locale().zeroDigit(), "0")
        self.assertFalse(monitor.threshold_enabled.isChecked())
        self.assertFalse(monitor.neck_threshold_spin.isEnabled())
        self.assertEqual(monitor.neck_threshold_spin.value(), 0.0)

        monitor.threshold_enabled.setChecked(True)
        self.assertTrue(monitor.neck_threshold_spin.isEnabled())
        self.assertEqual(monitor.neck_threshold_spin.value(), 10.0)
        monitor.neck_threshold_spin.setValue(12.5)
        self.assertEqual(monitor.neck_threshold_spin.value(), 12.5)

        monitor.threshold_enabled.setChecked(False)
        self.assertFalse(monitor.neck_threshold_spin.isEnabled())
        self.assertEqual(monitor.neck_threshold_spin.value(), 0.0)
        monitor.threshold_enabled.setChecked(True)
        self.assertEqual(monitor.neck_threshold_spin.value(), 12.5)

    def test_failed_end_preserves_samples_for_retry(self):
        self.start_monitoring()
        monitor = self.window.monitoring_page
        monitor.record_detection_sample(self.result)
        self.end.return_value = response({}, 503)
        monitor.handle_stop()
        self.assertEqual(monitor.session_id, 3)
        self.assertEqual(monitor.detection_count, 1)
        self.save.assert_not_called()
        self.end.return_value = response({"session_id": 3, "status": "COMPLETED"})
        monitor.handle_stop()
        self.assertEqual(self.window.session_summary_page.current_summary["detection_count"], 1)

    def test_summary_retry_after_api_failure(self):
        self.start_monitoring()
        self.window.monitoring_page.record_detection_sample(self.result)
        self.save.return_value = response({}, 503)
        self.window.monitoring_page.handle_stop()
        summary = self.window.session_summary_page
        self.assertEqual(summary.current_summary["summary_save_status"], "FAILED")
        self.assertTrue(summary.retry_button.isEnabled())
        self.assertFalse(summary.save_group.isHidden())
        self.save.return_value = response({"session_id": 3}, 201)
        summary.retry_save()
        self.assertEqual(summary.current_summary["summary_save_status"], "SAVED")

    def test_navigation_keeps_timer_and_returns_to_same_session(self):
        self.start_monitoring()
        monitor = self.window.monitoring_page
        self.window.show_dashboard()
        self.assertFalse(monitor.isVisible())
        for _ in range(20):
            if monitor.detection_count:
                break
            QTest.qWait(50)
        self.assertGreater(monitor.detection_count, 0)
        with patch.object(APIClient, "get", return_value=response([])):
            self.window.show_history()
        self.assertTrue(monitor.timer.isActive())
        self.assertEqual(monitor.session_id, 3)
        self.end.assert_not_called()
        self.assertIn("กำลังตรวจจับ", self.window.monitoring_status_label.text())
        self.window.show_monitor()
        self.assertIs(self.window.pages.currentWidget(), monitor)
        self.start.assert_called_once()

    def test_global_pause_resume_stop_while_on_history(self):
        self.start_monitoring()
        monitor = self.window.monitoring_page
        monitor.record_detection_sample(self.result)
        with patch.object(APIClient, "get", return_value=response([])):
            self.window.show_history()
        with patch.object(APIClient, "pause_session", return_value=response({"session_id": 3, "status": "PAUSED", "pause_count": 1})):
            self.window.global_pause_button.click()
        self.assertFalse(monitor.timer.isActive())
        self.assertIn("หยุดชั่วคราว", self.window.monitoring_status_label.text())
        self.assertEqual(
            self.window.global_pause_button.text(),
            "ทำต่อ",
        )
        self.window.show_monitor()
        self.assertTrue(monitor.is_paused)
        self.window.show_dashboard()
        with patch.object(APIClient, "resume_session", return_value=response({"session_id": 3, "status": "RUNNING", "paused_duration": 5})):
            self.window.global_pause_button.click()
        self.assertTrue(monitor.timer.isActive())
        self.window.global_stop_button.click()
        self.assertIs(self.window.pages.currentWidget(), self.window.session_summary_page)
        self.assertEqual(self.window.session_summary_page.current_summary["detection_count"], 1)
        self.assertFalse(self.window.global_pause_button.isEnabled())
        self.assertFalse(self.window.global_stop_button.isEnabled())
        self.assertFalse(monitor.pause_button.isEnabled())

    def test_close_saves_before_clearing_credentials(self):
        self.start_monitoring()
        TokenStore.set_token("test-token")
        self.window.monitoring_page.record_detection_sample(self.result)
        self.window.show_dashboard()
        def save_with_token(*args):
            self.assertEqual(TokenStore.get_token(), "test-token")
            return response({"session_id": 3}, 201)
        self.save.side_effect = save_with_token
        event = QCloseEvent()
        self.window.closeEvent(event)
        self.assertTrue(event.isAccepted())
        self.save.assert_called_once()
        self.assertIsNone(TokenStore.get_token())
        self.assertIsNone(self.window.monitoring_page.capture)

    def test_close_failure_preserves_token_and_statistics(self):
        self.start_monitoring()
        TokenStore.set_token("test-token")
        self.window.monitoring_page.record_detection_sample(self.result)
        self.end.return_value = response({}, 503)
        event = QCloseEvent()
        self.window.closeEvent(event)
        self.assertFalse(event.isAccepted())
        self.assertEqual(TokenStore.get_token(), "test-token")
        self.assertEqual(self.window.monitoring_page.detection_count, 1)
        self.save.assert_not_called()

    def test_close_save_failure_blocks_new_session_until_retry(self):
        self.start_monitoring()
        TokenStore.set_token("test-token")
        self.save.return_value = response({}, 503)
        event = QCloseEvent()
        self.window.closeEvent(event)
        self.assertFalse(event.isAccepted())
        self.assertEqual(TokenStore.get_token(), "test-token")
        self.window.show_dashboard()
        self.window.show_monitor()
        self.assertIs(self.window.pages.currentWidget(), self.window.session_summary_page)
        self.start.assert_called_once()
        self.save.return_value = response({"session_id": 3}, 201)
        self.window.session_summary_page.retry_save()
        self.window.closeEvent(event)
        self.assertTrue(event.isAccepted())
        self.end.assert_called_once()

    def test_logout_saves_and_opens_login(self):
        self.start_monitoring()
        TokenStore.set_token("test-token")
        with patch("app.ui.windows.login_window.LoginWindow") as login:
            self.window.logout()
            login.return_value.show.assert_called_once()
        self.save.assert_called_once()
        self.assertIsNone(TokenStore.get_token())

    def test_logout_failure_keeps_current_window(self):
        self.start_monitoring()
        TokenStore.set_token("test-token")
        self.save.return_value = response({}, 503)
        with patch("app.ui.windows.login_window.LoginWindow") as login:
            self.window.logout()
            login.assert_not_called()
        self.assertEqual(TokenStore.get_token(), "test-token")
        self.assertTrue(self.window.isVisible())

    def test_stop_from_paused_saves_same_session(self):
        self.start_monitoring()
        with patch.object(APIClient, "pause_session", return_value=response({"session_id": 3, "status": "PAUSED", "pause_count": 1})):
            self.window.global_pause_button.click()
        self.window.show_dashboard()
        self.window.global_stop_button.click()
        self.end.assert_called_once_with(3)
        self.save.assert_called_once()

    def test_camera_failure_keeps_statistics_until_end_retry(self):
        self.start_monitoring()
        monitor = self.window.monitoring_page
        monitor.record_detection_sample(self.result)
        self.capture.read.return_value = (False, None)
        self.end.return_value = response({}, 503)
        self.window.show_dashboard()
        monitor.update_frame()

        self.assertTrue(
            monitor.timer.isActive()
        )

        self.assertIsNotNone(
            monitor.camera_gap_started_at
        )

        self.assertEqual(
            monitor.detection_count,
            1,
        )

        self.assertIsNone(
            monitor.capture
        )
        self.assertFalse(self.window.global_pause_button.isEnabled())
        self.assertTrue(self.window.global_stop_button.isEnabled())
        self.end.return_value = response({"session_id": 3, "status": "COMPLETED"})
        self.window.global_stop_button.click()
        self.assertEqual(self.window.session_summary_page.current_summary["detection_count"], 1)
    def test_stale_session_yes_interrupts_and_opens_camera_setup(self):
        stale = {
            "session_id": 77,
            "status": "RUNNING",
        }

        self.find_unclosed_sessions.return_value = [
            stale
        ]

        with patch(
            "app.ui.windows.main_window.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ), patch(
            "app.ui.windows.main_window.interrupt_previous_session"
        ) as interrupt_previous_session:

            self.window.show_monitor()

        interrupt_previous_session.assert_called_once_with(
            77
        )

        self.assertIs(
            self.window.pages.currentWidget(),
            self.window.camera_setup_page,
        )


    def test_stale_session_no_keeps_session_unresolved(self):
        stale = {
            "session_id": 77,
            "status": "PAUSED",
        }

        self.find_unclosed_sessions.return_value = [
            stale
        ]

        with patch(
            "app.ui.windows.main_window.QMessageBox.question",
            return_value=QMessageBox.StandardButton.No,
        ), patch(
            "app.ui.windows.main_window.interrupt_previous_session"
        ) as interrupt_previous_session:

            self.window.show_monitor()

        interrupt_previous_session.assert_not_called()

        self.assertIs(
            self.window.pages.currentWidget(),
            self.window.dashboard_page,
        )

        self.assertIn(
            "การตรวจจับครั้งก่อนยังไม่ได้รับการแก้ไข",
            self.window.monitoring_status_label.text(),
        )

        # กด Monitor อีกรอบต้องตรวจ session ค้างใหม่
        with patch(
            "app.ui.windows.main_window.QMessageBox.question",
            return_value=QMessageBox.StandardButton.No,
        ):
            self.window.show_monitor()

        self.assertGreaterEqual(
            self.find_unclosed_sessions.call_count,
            2,
        )


    def test_stale_session_interrupt_failure_blocks_new_monitoring(self):
        stale = {
            "session_id": 77,
            "status": "RUNNING",
        }

        self.find_unclosed_sessions.return_value = [
            stale
        ]

        with patch(
            "app.ui.windows.main_window.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ), patch(
            "app.ui.windows.main_window.interrupt_previous_session",
            side_effect=RuntimeError(
                "Cannot interrupt previous session"
            ),
        ) as interrupt_previous_session:

            self.window.show_monitor()

        interrupt_previous_session.assert_called_once_with(
            77
        )

        self.assertIs(
            self.window.pages.currentWidget(),
            self.window.dashboard_page,
        )

        self.assertIn(
            "ตรวจสอบการตรวจจับครั้งก่อนไม่สำเร็จ",
            self.window.monitoring_status_label.text(),
        )


if __name__ == "__main__":
    unittest.main()
