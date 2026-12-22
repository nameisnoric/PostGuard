# Handoff: แก้บทความ PostGuard ตาม Reviewer (AUCC2027)

อัปเดตล่าสุด: 2026-12-22 · branch `feat/detection-rate-and-fps` (ยังไม่ push)

## บริบท
- ส่ง AUCC2027 รอบแรกแล้ว ได้ comment Reviewer 1 (4 ข้อ) และ Reviewer 3 (7 ข้อ) ผู้จัดให้แก้ตามข้อเสนอแนะ จัดรูปแบบตามแบบฟอร์ม และชำระเงิน
- **บทความฉบับแก้:** `docs/paper/PostGuard_AUCC2027_v2.md` (ฉบับเก่า `_revised.md` เก็บไว้เทียบ)
- **จดหมายตอบ reviewer:** `docs/paper/response_letter.md` (อ้างเลขตาราง/หัวข้อของ v2)
- แผนภาพสถาปัตยกรรม: `docs/paper/architecture.svg` (R3-3)
- ผู้ใช้อนุญาตให้แก้บทความแล้ว และให้ commit แยกทีละขั้นตามที่สั่ง
- **ห้าม commit** `desktop/app/vision/mediapipe_detection/posture/posture_features.py` (คนอื่นแก้ค้างไว้ เปลี่ยนแค่ comment)

## การตัดสินใจของผู้ใช้
1. ชื่อเรื่องเพิ่มคำกำกับ "ตามเกณฑ์ Modified RULA ที่โครงงานกำหนด" / "Based on a Modified RULA" (ต้องเช็กว่าต้องแจ้งผู้จัดหรือแก้ชื่อในระบบส่งหรือไม่)
2. ไม่ทดลองเพิ่ม ใช้คลิปเดิมเท่านั้น อะไรที่ไม่มีแหล่งอ้างอิงตัดออก
3. ชุด A ใช้ตัวเลขเดิมในบทความ ไม่ขอไฟล์จากเพื่อน (ไม่มีวิดีโอ/ผลรายเฟรมของ A) ชุด B ใช้ผลที่รันใหม่ รายงาน A, B แยกก่อนผลรวม
4. ผู้เข้าร่วม 2 คน ผู้กำกับป้ายไม่ได้ดูผลระบบระหว่างกำกับ และไม่ได้ปรับเพื่อให้คะแนนดีขึ้น
5. ข้อมูล NewBaseline1–3 เป็นชุด B (ป้าย "setup A แสงย้อน" ในไฟล์ไม่ต้องสนใจ)
6. แอป: Monitoring ตรวจจับทุก 2 เฟรม (~15 Hz) และเพิ่มตัววัดความเร็วตรวจจับ ไม่แก้แอปเพิ่มนอกจากนี้
7. ทางเลือก ก: บทความรายงานผลไหล่ที่เกณฑ์ −3°/+3° ซึ่งแอปใช้จริง (ไม่แก้แอปกลับเป็น −2°/+4°)

## งานที่เสร็จแล้ว (commit แล้ว)
| commit | งาน |
|---|---|
| 457d130 | Monitoring ตรวจจับทุก 2 เฟรม + detection rate/processing ms ในหน้าสรุป, `fps_benchmark.py`, `blink_rate_validation.py`, เทสใหม่ 4 ตัว |
| 5abbbd3 | ร่างบทความและ response letter |
| 0d66516 | เขียนบทความใหม่ทั้งฉบับ (v2) |
| bf2bccf | ชื่อเรื่องเพิ่ม Modified RULA |
| 923b880 | อ้างอิง [9] [10] |
| a9db28f | `baseline_comparison.py` + ตาราง 8 + แก้บทความให้ตรงโค้ด + ผลไหล่ที่เกณฑ์ระบบ |
| ba104f6 | ตาราง 12, 13 เพิ่มคอลัมน์ชุด B ระบบรุ่นปัจจุบัน |
| ebc07a1 | ผล FPS ในตาราง 16, บทคัดย่อ, letter R3-7 |
| 397878d | ย่อบทคัดย่อ (อังกฤษ 221 คำ) + ผลกะพริบ 15 Hz |

## ข้อเท็จจริงจากโค้ด (ตรวจแล้ว)
- **การจำแนกท่า** ใช้มุมดิบเทียบ `DEFAULT_RULES` ใน `backend/camera_card/posture_assessment/current_posture_assessment.py`: ไหล่ −3/+3, คอเอียงซ้าย >+5 / ขวา <−7, ก้ม–เงย ±10 (ไหล่เปลี่ยนเป็น ±3 ใน commit eb799c4) = ไหล่ใช้ค่า Research, คอใช้ค่า Production
- **Baseline** ใช้แค่แสดงผลต่าง + ตรวจ STABLE/CHANGED (`desktop/app/services/baseline_comparison_service.py`) ไม่ได้ใช้จำแนกท่า; การปรับเทียบตรวจแค่ความนิ่ง (`personal_baseline.py:107-120`) ไม่ตรวจว่าท่าถูก
- **Modified RULA** (`backend/camera_card/posture_score/modified_rula.py`): คะแนน 1–7 = คอพื้นฐาน 1–4 + คอเอียง +1 + ไหล่ไม่สมมาตร +1 + คงท่า ≥60 วิ +1; แสดง 0–100 = (s−1)/6×100; ระดับความเสี่ยงจาก `risk_level_mapper.py` (นโยบายโครงงาน ไม่ใช่ RULA Action Level)
- **อัตราตรวจจับ:** Monitoring QTimer 30 ms ตรวจทุก 2 เฟรม (~15 Hz, `DETECTION_FRAME_INTERVAL = 2`); หน้า Baseline ยังทุก 5 เฟรม; summary มี `detection_rate_hz`, `detection_processing_ms_mean/_p95` แต่ไม่ส่งเข้า backend (payload whitelist)
- ระยะเวลาคงท่า/อัตรากะพริบต่อนาทีใช้ `time.monotonic()` ไม่ขึ้นกับ FPS

## ผลการทดสอบ
- **ซอฟต์แวร์:** 772 กรณี ผ่าน 770 (desktop 487/487, backend 57/57, camera_card 230/232) — fail 2 ตัวเดิม `test_real_resolution_clears_alert_state`, `test_real_return_to_neutral_resolves_event` (ได้ DATA_GAP แทน RESOLVED) ยังไม่แก้
  - คำสั่ง: `cd desktop && QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest ...`; camera_card ต้องใช้ `PYTHONPATH=. -s camera_card/mediapipe_detection/tests -t camera_card/mediapipe_detection/tests`
- **ท่าควบคุมชุด B** (`Validation PostGuard/NewTestPosture{,2,3}`): ไหล่ −3/+3 Macro F1 61.77 (−2/+4 = 54.04), คอเอียง 34.58, ก้ม–เงย Acc 98.52
- **Baseline comparison** (`desktop/tools/video_validation/baseline_comparison.py` → `Validation PostGuard/Baseline_comparison/`): ไหล่ −3/+3 ไม่ใช้/Baseline วัดจริง/Baseline ช่วงต้นคลิป = 61.77/83.03/85.93; −2/+4 = 54.04/67.13/63.16; คอเอียง 34.58/33.24/28.92; ก้ม–เงย 98.00/98.08/98.03 (−3/+3 อ่านจากไฟล์ PostureResearchShoulder ให้ตรงตาราง 9)
- **ท่านั่งธรรมชาติชุด B** ระบบรุ่นปัจจุบัน (15 Hz, ไหล่ ±3; ผลใน `Validation PostGuard/BlinkRate_validation/Natural_B/stride2`): ท่าที่ต้องเตือน 26/70 (37.14%), รวม 56/106; รายคลิป 7/25, 14/31, 5/14; ที่ 30 Hz เกณฑ์ใหม่ 28/70; เดิม 29/70 (รวม A+B เดิม 92/282 = 32.62%, 183/380 = 48.16% คงไว้เพราะ R3-6 อ้าง)
- **กะพริบ:** คลิปเฉพาะ B 15 Hz P 97.83 R 69.23 (30 Hz 97.56/61.54); ธรรมชาติ B 15 Hz P 45.74 R 34.58; ธรรมชาติ A+B 30 Hz 41.80/26.78
- **FPS** (`Validation PostGuard/FPS_benchmark_idle2/`, เครื่องว่าง, ทุกเฟรม 54,751 เฟรม): 45.12 ms/เฟรม (P95 69.63) = 22.16 FPS; MediaPipe 41.23 ms, ชดเชยมุม 3.38, ที่เหลือ 0.52; 94.8% ของเฟรม ≤66.7 ms; ตัด 1 เฟรมที่เครื่องพัก (~81 นาที) ออก; ผลใน `FPS_benchmark/` เก่าใช้ไม่ได้ (รันตอนเครื่องมีงานอื่น)
- CPU: Intel Family 6 Model 186, 8C/12T, RAM 16 GB, Windows 11 (ชื่อรุ่นเต็มรอผู้ใช้)

## ตารางในบทความ v2
1 RULA · 2 คะแนน · 3 เกณฑ์ · 4 ชุดข้อมูล · 5 เทส · 6 มุมกล้อง · 7 Baseline SD · 8 มี/ไม่มี Baseline · 9 ไหล่ · 10 คอเอียง · 11 ก้ม–เงย · 12 ธรรมชาติรายท่า · 13 ธรรมชาติรายคลิป B · 14 กะพริบเฉพาะ · 15 กะพริบธรรมชาติ B · 16 FPS

## งานถัดไปที่ค้าง
1. **ข้อมูลที่ผู้ใช้ต้องให้** (ช่อง `[ต้องเติม]` ในบทความและ letter):
   - รุ่น CPU (Settings → System → About)
   - ยืนยันชุดละ 1 คน, จำนวนผู้กำกับป้าย, แสง/ฉากหลัง/ระยะกล้องของชุด B (ตาราง 4)
   - วิธีเลือกเกณฑ์ Production แบบไม่สมมาตร และใช้คลิปชุดเดียวกับที่รายงานผลหรือไม่ (5.3, ข้อจำกัดข้อ 4, letter R1-2)
   - เครื่องมือวัดมุมอ้างอิงของการชดเชยมุมกล้อง (5.5, letter R1-4)
   - สาเหตุที่คลิป B-3 ตรวจกะพริบได้น้อย (3/48)
   - ภาพหน้าจอแอป 2–3 ภาพ (6.1)
   - [9] article number และยืนยันตัวเลข 37.9%
2. ตรวจภาษาไทยทั้งฉบับ
3. ย้ายลงแบบฟอร์ม Word AUCC2027 แล้วลบหมายเหตุผู้เขียน (บรรทัด 4) และช่อง `[ต้องเติม]` ทั้งหมด
4. (ทางเลือก) แก้ 2 test ที่ fail — ถามผู้ใช้ก่อน
5. ชำระเงินภายในกำหนด
