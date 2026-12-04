import unittest

import smart_layout


class OrphanPunctuationLayoutTests(unittest.TestCase):
    def setUp(self):
        self.settings = {"columns": 17, "font": "微软雅黑", "pair_fill": True}
        self.first = "我还站在这里，顾瑶已经捧着香槟，"
        self.following = "笑出了眼泪。"
        self.smell = "我能闻到每个人心里最依赖的味道。"
        self.father = "父亲身上是妹妹最喜欢的水蜜桃味。"
        self.mother = "母亲身上也是。"

    def test_image_one_is_changed_in_the_actual_text(self):
        source = "\u3000\u3000" + self.first + "\n\n  " + self.following
        result = smart_layout.format_document(source, self.settings)
        self.assertEqual(result["text"], self.first + self.following)
        self.assertEqual(result["merged"], 1)
        self.assertEqual(result["split"], 0)
        self.assertEqual(result["unresolved_orphans"], 0)
        self.assertEqual(result["visual_lines"], [
            {"text": self.first[:-1], "indent": 2},
            {"text": "，" + self.following, "indent": 0},
        ])
        self.assertFalse(result["text"].startswith((" ", "\u3000")))
        self.assertEqual(smart_layout.format_document(result["text"], self.settings)["text"], result["text"])

    def test_image_two_stops_as_soon_as_the_combined_paragraph_is_fixed(self):
        source = "\n".join([self.smell, self.father, self.mother])
        result = smart_layout.format_document(source, self.settings)
        self.assertEqual(result["text"], self.smell + self.father + "\n" + self.mother)
        self.assertEqual(result["merged"], 1)
        self.assertEqual(result["unresolved_orphans"], 0)
        self.assertEqual(result["visual_lines"], [
            {"text": self.smell[:-1], "indent": 2},
            {"text": "。" + self.father, "indent": 0},
            {"text": self.mother, "indent": 2},
        ])
        self.assertEqual(smart_layout.format_document(result["text"], self.settings)["text"], result["text"])

    def test_other_widths_and_short_lines_do_not_trigger_merges(self):
        source = self.first + "\n" + self.following
        for columns in (13, 20):
            with self.subTest(columns=columns):
                result = smart_layout.format_document(source, {**self.settings, "columns": columns})
                self.assertEqual(result["text"], source)
                self.assertEqual(result["merged"], 0)
        for text in ("我站在这里，\n她笑着回答。", "他说：\n“好的。”", "甲" * 15 + "去。\n她回头了。"):
            with self.subTest(text=text):
                result = smart_layout.format_document(text, self.settings)
                self.assertEqual(result["text"], text)
                self.assertEqual(result["merged"], 0)

    def test_following_paragraph_is_rechecked_after_every_merge(self):
        a = "甲" * 4 + "，"
        b = "乙" * 5 + "。"
        c = "后面结束。"
        d = "保持下一段。"
        result = smart_layout.format_document("\n".join([a, b, c, d]), {"columns": 6})
        self.assertEqual(result["text"], a + b + c + "\n" + d)
        self.assertEqual(result["merged"], 2)
        self.assertEqual(result["unresolved_orphans"], 0)
        self.assertEqual(result["text"].replace("\n", ""), a + b + c + d)

    def test_merged_paragraph_with_later_punctuation_stays_merged_on_reapply(self):
        first = "甲" * 15 + "，"
        following = "乙" * 13 + "，" + "丙" * 5 + "。"
        initial = smart_layout.format_document(first + "\n" + following, self.settings)
        self.assertEqual(initial["text"], first + following)
        again = smart_layout.format_document(initial["text"], self.settings)
        self.assertEqual(again["text"], initial["text"])
        self.assertEqual(again["split"], 0)

    def test_selected_prefix_does_not_cross_its_input_boundary(self):
        source = "\n".join([self.first, self.following, "下一段。"])
        restricted = smart_layout.format_document(source, {**self.settings, "prefix_lines": 1})
        self.assertEqual(restricted["text"], source)
        self.assertEqual(restricted["merged"], 0)
        self.assertEqual(restricted["unresolved_orphans"], 1)
        allowed = smart_layout.format_document(source, {**self.settings, "prefix_lines": 2})
        self.assertEqual(allowed["text"], self.first + self.following + "\n下一段。")

    def test_dialogue_chapter_and_transition_boundaries_are_not_joined(self):
        for follow in ("“她开口了。”", "第十章 风起", "下一秒，她转身离开。", "【我知道了。】"):
            with self.subTest(follow=follow):
                result = smart_layout.format_document(self.first + "\n" + follow, self.settings)
                self.assertEqual(result["text"], self.first + "\n" + follow)
                self.assertEqual(result["merged"], 0)
                self.assertEqual(result["unresolved_orphans"], 1)

    def test_explicit_punctuation_only_line_is_attached_without_losing_text(self):
        content = "甲" * 15
        source = content + "\n。\n后面结束。"
        result = smart_layout.format_document(source, self.settings)
        self.assertEqual(result["text"], content + "。后面结束。")
        self.assertEqual(result["merged"], 2)
        self.assertEqual(result["unresolved_orphans"], 0)
        self.assertEqual(result["added_pairs"], 0)

    def test_punctuation_just_outside_selected_range_is_reported_but_not_joined(self):
        source = "甲" * 15 + "\n。\n后面结束。"
        result = smart_layout.format_document(source, {**self.settings, "prefix_lines": 1})
        self.assertEqual(result["text"], source)
        self.assertEqual(result["merged"], 0)
        self.assertEqual(result["unresolved_orphans"], 1)

    def test_unfixable_symbol_only_visual_row_does_not_pull_in_other_text(self):
        source = "甲" * 15 + "，" * 17 + "\n其他内容。"
        result = smart_layout.format_document(source, self.settings)
        self.assertEqual(result["text"], source)
        self.assertEqual(result["merged"], 0)
        self.assertEqual(result["unresolved_orphans"], 1)

    def test_graphemes_and_literal_whitespace_survive(self):
        first = "甲" * 15 + "，"
        following = "Cafe\u0301 与 👩\u200d👧 在这里。"
        result = smart_layout.format_document(first + "\n" + following, self.settings)
        self.assertEqual(result["text"], first + following)
        self.assertEqual(result["added_pairs"], 0)

    def test_detection_is_incremental_and_cancellable(self):
        checks = []

        def cancelled():
            checks.append(True)
            return len(checks) > 2

        with self.assertRaises(smart_layout.LayoutCancelled):
            smart_layout.format_document("甲" * 12000, self.settings, cancel_check=cancelled)


if __name__ == "__main__":
    unittest.main()
