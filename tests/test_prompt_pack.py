"""Unit tests for scripts/prompt_pack.py (stdlib unittest, no network)."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import prompt_pack  # noqa: E402


def make_pack():
    return {
        "schema_version": 1,
        "project": {
            "title": "测试短片",
            "source_url": "https://example.com/video",
            "source_duration": 4.0,
            "aspect_ratio": "16:9",
            "resolution": "1280x720",
            "source_fps": 30,
            "target_models": ["muse", "seedance", "kling", "veo", "generic"],
            "style_bible_zh": "暖色电影感 3D 动画，柔和晨光。",
            "style_bible_en": "Warm cinematic 3D animation, soft morning light.",
        },
        "assets": {
            "characters": [
                {
                    "id": "MIA",
                    "name": "米娅",
                    "bible_zh": "二十多岁的年轻女性，深棕色蓬松卷发，圆框眼镜，米白条纹睡衣。",
                    "bible_en": "Young woman in her twenties, voluminous dark curly hair, round glasses, cream striped pajamas.",
                }
            ],
            "locations": [],
        },
        "shots": [
            {
                "id": "S01",
                "start": 0.0,
                "end": 2.0,
                "dur": 2.0,
                "title": "闹钟与熟睡的脸",
                "mode": "i2v",
                "first_frame": "frames/S01_first.jpg",
                "image_prompt": {
                    "zh": "大特写，清晨卧室暖光，年轻卷发女性侧卧在橙白格纹被窝里熟睡，前景床头柜上的米色圆角电子闹钟显示 7:00，浅景深，暖橙与奶油色调，3D 动画电影质感。",
                    "en": "Extreme close-up, warm morning bedroom light, young curly-haired woman asleep under an orange gingham quilt, cream rounded alarm clock on the nightstand reading 7:00, shallow depth of field, warm orange and cream palette, cinematic 3D animation.",
                },
                "video_prompt": {
                    "zh": "固定机位大特写。0–1.2秒：女生闭眼均匀呼吸，卷发随呼吸轻颤；1.2–2.0秒：闹钟橙色数字轻微闪一下，女生睫毛微动但继续熟睡。暖色晨光稳定，无镜头推拉。",
                    "en": "Locked-off extreme close-up. 0-1.2s: the woman breathes slowly with her eyes closed, curls trembling slightly; 1.2-2.0s: the orange alarm digits flicker once, her lashes twitch but she keeps sleeping. Warm morning light stays stable, no camera move.",
                },
                "negative_prompt": {"zh": "换脸，额外手指，文字变形，画面抖动", "en": "face swap, extra fingers, warped text, flicker"},
                "audio": {"zh": "室内安静，轻微呼吸声，闹钟一声短促电子提示音。"},
                "muse": {
                    "logline": "清晨七点，闹钟响了一下，她却睡得更沉。",
                    "beats": ["0–1.2秒：女生闭眼熟睡，卷发随呼吸轻颤。", "1.2–2.0秒：闹钟数字轻闪，女生睫毛动了动仍不醒。"],
                    "camera": "固定机位，大特写，无推拉摇移。",
                },
                "framing_grid": {"MIA 脸部": "x=55–95%，y=20–90%", "闹钟": "x=3–28%，y=62–95%"},
                "evidence": {"frames": ["frames/S01_first.jpg"], "confidence": "direct"},
            },
            {
                "id": "S02",
                "start": 2.0,
                "end": 4.0,
                "dur": 2.0,
                "title": "小机器人探头",
                "mode": "t2v",
                "image_prompt": {
                    "zh": "平视中近景，奶油白迷你服务机器人从床边探出圆润机身，黑色面屏上两只青色发光竖条眼睛，橙色关节，背景是墨绿色墙板与格子窗，暖晨光，3D 动画电影质感。",
                    "en": "Eye-level medium close-up, a cream-white miniature service robot peeks over the bed with a rounded body, black face screen showing two cyan glowing bar eyes and orange joints, dark green wall panels and grid windows behind, warm morning sun, cinematic 3D animation.",
                },
                "video_prompt": {
                    "zh": "平视中近景，镜头缓慢向左平移。0–1秒：小机器人从画面右侧探出圆脑袋，青色眼睛眨两下；1–2秒：它抬起一只橙色关节小手朝床边挥了挥。背景窗格与绿墙保持稳定。",
                    "en": "Eye-level medium close-up with a slow leftward truck. 0-1s: the little robot peeks in from frame right and its cyan eyes blink twice; 1-2s: it raises one orange-jointed hand and waves toward the bed. Window frames and green walls stay stable.",
                },
                "audio": {"zh": "轻声机械伺服音，一声俏皮的电子哔声。"},
                "muse": {
                    "logline": "小机器人悄悄探出头，准备叫醒主人。",
                    "beats": ["0–1秒：机器人探出圆脑袋，眼睛眨两下。", "1–2秒：它抬起小手朝床边挥了挥。"],
                },
            },
        ],
        "generation_groups": [
            {"id": "G01", "title": "卧室开场", "shot_ids": ["S01", "S02"], "target_model": "muse"}
        ],
    }


class ValidateTests(unittest.TestCase):
    def test_valid_pack_has_no_errors(self):
        errors, warnings = prompt_pack.validate_pack(make_pack())
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_gap_and_overlap_are_detected(self):
        pack = make_pack()
        pack["shots"][1]["start"] = 2.2
        pack["shots"][1]["dur"] = 1.8
        errors, _ = prompt_pack.validate_pack(pack)
        self.assertTrue(any("空档" in e for e in errors))

        pack = make_pack()
        pack["shots"][1]["start"] = 1.8
        pack["shots"][1]["dur"] = 2.2
        pack["shots"][1]["end"] = 4.0
        errors, _ = prompt_pack.validate_pack(pack)
        self.assertTrue(any("重叠" in e for e in errors))

    def test_uncovered_end_and_bad_duration_are_detected(self):
        pack = make_pack()
        pack["shots"][1]["end"] = 3.5
        pack["shots"][1]["dur"] = 1.5
        errors, _ = prompt_pack.validate_pack(pack)
        self.assertTrue(any("未覆盖到成片结尾" in e for e in errors))

        pack = make_pack()
        pack["shots"][0]["dur"] = 1.8
        errors, _ = prompt_pack.validate_pack(pack)
        self.assertTrue(any("不一致" in e for e in errors))

    def test_missing_or_placeholder_prompts_are_detected(self):
        pack = make_pack()
        pack["shots"][0]["image_prompt"]["en"] = ""
        pack["shots"][1]["video_prompt"]["zh"] = "<pending>"
        errors, _ = prompt_pack.validate_pack(pack)
        self.assertTrue(any("image_prompt.en" in e for e in errors))
        self.assertTrue(any("占位符" in e for e in errors))

    def test_i2v_requires_first_frame(self):
        pack = make_pack()
        del pack["shots"][0]["first_frame"]
        errors, _ = prompt_pack.validate_pack(pack)
        self.assertTrue(any("需要 first_frame" in e for e in errors))

    def test_group_continuity_and_limit(self):
        pack = make_pack()
        pack["generation_groups"][0]["shot_ids"] = ["S01"]
        _, warnings = prompt_pack.validate_pack(pack)
        self.assertTrue(any("未进入任何 generation_group" in w for w in warnings))

        pack = make_pack()
        pack["shots"][0]["end"] = 9.0
        pack["shots"][0]["dur"] = 9.0
        pack["shots"][1]["start"] = 9.0
        pack["shots"][1]["end"] = 12.0
        pack["shots"][1]["dur"] = 3.0
        pack["project"]["source_duration"] = 12.0
        pack["generation_groups"][0]["target_model"] = "veo"
        errors, _ = prompt_pack.validate_pack(pack)
        self.assertTrue(any("超过 Google Veo 单次上限" in e for e in errors))

        pack = make_pack()
        pack["shots"][0]["model_prompts"] = {"nope": {"zh": "x"}}
        errors, _ = prompt_pack.validate_pack(pack)
        self.assertTrue(any("未知目标" in e for e in errors))

    def test_long_shot_warns_and_duration_split_must_be_bool(self):
        pack = make_pack()
        pack["shots"][0]["end"] = 16.0
        pack["shots"][0]["dur"] = 16.0
        pack["shots"][1]["start"] = 16.0
        pack["shots"][1]["end"] = 19.0
        pack["shots"][1]["dur"] = 3.0
        pack["project"]["source_duration"] = 19.0
        pack["shots"][0]["is_duration_split"] = True
        pack["generation_groups"][0]["target_model"] = "muse"
        errors, warnings = prompt_pack.validate_pack(pack)
        self.assertEqual(errors, [])
        self.assertTrue(any("超过 15s" in w for w in warnings))

        pack["shots"][0]["is_duration_split"] = "yes"
        errors, _ = prompt_pack.validate_pack(pack)
        self.assertTrue(any("is_duration_split 必须是 true/false" in e for e in errors))


class RenderTests(unittest.TestCase):
    def test_build_writes_expected_files_and_prompts(self):
        pack = make_pack()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "frames").mkdir()
            (tmp_path / "frames" / "S01_first.jpg").write_bytes(b"fake-jpeg")
            pack_path = tmp_path / "prompt_pack.json"
            pack_path.write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
            out = tmp_path / "out"
            errors, warnings, report = prompt_pack.render_pack(pack, out, tmp_path)
            self.assertEqual(errors, [])
            self.assertEqual(warnings, [])
            self.assertEqual(report["shots"], 2)
            self.assertAlmostEqual(report["timeline_covered"], 4.0)
            for name in [
                "分镜图提示词.md",
                "视觉复核清单.md",
                "视频提示词_Muse_Video_2.md",
                "视频提示词_Seedance_2.0.md",
                "视频提示词_Kling.md",
                "视频提示词_Google_Veo.md",
                "视频提示词_通用视频模型.md",
                "generation_manifest.json",
                "validation_report.json",
            ]:
                self.assertTrue((out / name).is_file(), name)

            image_md = (out / "分镜图提示词.md").read_text(encoding="utf-8")
            self.assertIn("大特写，清晨卧室暖光", image_md)
            self.assertIn("SHA-256", image_md)
            review_md = (out / "视觉复核清单.md").read_text(encoding="utf-8")
            self.assertIn("生成前总复核", review_md)
            self.assertIn("S01", review_md)
            muse_md = (out / "视频提示词_Muse_Video_2.md").read_text(encoding="utf-8")
            self.assertIn("[时长/画幅] 2.00秒 / 16:9", muse_md)
            self.assertIn("剧情/节拍", muse_md)
            self.assertIn("多镜连生分组", muse_md)
            self.assertIn("到点硬切", muse_md)
            seed_md = (out / "视频提示词_Seedance_2.0.md").read_text(encoding="utf-8")
            self.assertIn("@图片1", seed_md)
            self.assertIn("底片纯净", seed_md)
            kling_md = (out / "视频提示词_Kling.md").read_text(encoding="utf-8")
            self.assertIn("负面提示词", kling_md)
            veo_md = (out / "视频提示词_Google_Veo.md").read_text(encoding="utf-8")
            self.assertIn("Clean plate", veo_md)

            manifest = json.loads((out / "generation_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(manifest["targets"]), 5)
            shots = manifest["targets"]["seedance"]["shots"]
            self.assertAlmostEqual(sum(s["duration"] for s in shots), 4.0)
            self.assertEqual(manifest["targets"]["seedance"]["shots"][0]["first_frame"], "frames/S01_first.jpg")
            self.assertIn("evidence_sha256", manifest)
            self.assertIn("S01::frames/S01_first.jpg", manifest["evidence_sha256"])

    def test_cli_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pack_path = tmp_path / "prompt_pack.json"
            pack_path.write_text(json.dumps(make_pack(), ensure_ascii=False), encoding="utf-8")
            out = tmp_path / "out"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "prompt_pack.py"), "build", str(pack_path), "-o", str(out), "--targets", "muse,veo"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue((out / "分镜图提示词.md").is_file())
            self.assertFalse((out / "视频提示词_Kling.md").exists())
            report = json.loads((out / "validation_report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["targets"], ["muse", "veo"])

            bad = make_pack()
            bad["shots"][0]["start"] = 0.5
            bad_path = tmp_path / "bad.json"
            bad_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "prompt_pack.py"), "validate", str(bad_path)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("未从 0 开始", proc.stdout)


if __name__ == "__main__":
    unittest.main()
