import unittest

import smart_layout


class SmartLayoutTests(unittest.TestCase):
    def test_basic_cleanup_is_global_and_preserves_content(self):
        source = "  甲 内文  空格！！\r\n\r\n\u3000\u3000乙。\r\n  \r\n\t……\n"
        result = smart_layout.format_document(source, {"prefix_lines": 1})
        self.assertEqual(result["text"], "甲 内文  空格！！\n乙。\n……")
        self.assertEqual((result["cleaned_lines"], result["processed_lines"], result["untouched_lines"]), (3, 1, 2))
        self.assertNotIn("段前缩进", result["text"])

    def test_boundary_punctuation_drives_real_break(self):
        source = "我推开门，看见门口站着一个人，手里还握着手机。"
        result = smart_layout.format_document(source, {"columns": 17})
        self.assertEqual(result["text"], "我推开门，看见门口站着一个人，\n手里还握着手机。")
        self.assertEqual(result["text"].replace("\n", ""), source)

    def test_quote_boundary_prefers_preserving_complete_dialogue(self):
        source = "电话那头，女儿声音发颤：“妈，她男朋友好像在敲我门。”"
        result = smart_layout.format_document(source, {"columns": 17})
        self.assertEqual(result["text"], "电话那头，女儿声音发颤：\n“妈，她男朋友好像在敲我门。”")
        self.assertEqual(result["added_pairs"], 0)

    def test_transition_gets_real_break_without_rewriting(self):
        source = "上一世，我没当回事。只让她把门反锁，明天再找房东投诉。可第二天，清晨，女儿从十八楼上跳了下去。"
        result = smart_layout.format_document(source, {"columns": 17})
        self.assertIn("投诉。\n可第二天", result["text"])
        self.assertEqual(result["text"].replace("\n", ""), source)

    def test_confident_quote_split_adds_only_a_pair(self):
        source = "“" + "甲" * 8 + "，" + "乙" * 6 + "。”"
        result = smart_layout.format_document(source, {"columns": 17})
        self.assertEqual(result["text"], "“" + "甲" * 8 + "，”\n“" + "乙" * 6 + "。”")
        self.assertEqual(result["added_pairs"], 1)
        disabled = smart_layout.format_document(source, {"columns": 17, "pair_fill": False})
        self.assertEqual(disabled["text"], source)

    def test_orphan_quote_without_next_paragraph_keeps_original(self):
        source = "“我要报璟，我女儿被歹人挟持。”"
        result = smart_layout.format_document(source, {"columns": 17})
        self.assertEqual(result["text"], source)
        self.assertEqual(result["added_pairs"], 0)
        self.assertEqual(result["unresolved_orphans"], 1)

    def test_bracketed_message_is_not_split_into_new_messages(self):
        source = "【我男朋友人很好，只是来陪我一晚，她非说自己不安全。】"
        result = smart_layout.format_document(source, {"columns": 17})
        self.assertEqual(result["text"], source)
        self.assertEqual(result["added_pairs"], 0)

    def test_prefix_boundary_uses_cleaned_nonempty_input_lines(self):
        source = "\u3000我推开门，看见走廊站着一个人，手里还握着手机。\n\n  后续！！\n  ……\n"
        result = smart_layout.format_document(source, {"columns": 17, "prefix_lines": 1})
        self.assertEqual(result["processed_lines"], 1)
        self.assertEqual(result["untouched_lines"], 2)
        self.assertTrue(result["text"].endswith("\n后续！！\n……"))

    def test_not_joining_across_prefix_boundary(self):
        source = "电话那头，女儿声音发颤：\n“妈，她男朋友好像在敲我门。”"
        result = smart_layout.format_document(source, {"prefix_lines": 1})
        self.assertEqual(result["text"], source)
        self.assertEqual(result["merged"], 0)

    def test_preserves_url_and_number_tokens(self):
        source = "请打开 https://example.com/a?x=123,y=456 查看，再拨打 1,806 电话。"
        result = smart_layout.format_document(source, {"columns": 13})
        self.assertIn("https://example.com/a?x=123,y=456", result["text"])
        self.assertIn("1,806", result["text"])
        self.assertEqual(result["text"].replace("\n", ""), source)

    def test_unmatched_quote_does_not_invent_a_pair(self):
        source = "他说：“这一段内容没有结束引号，但依然包含后面的正文。"
        result = smart_layout.format_document(source, {"columns": 13})
        self.assertEqual(result["added_pairs"], 0)
        self.assertEqual(result["text"].replace("\n", ""), source)

    def test_preview_indent_is_not_in_saved_text(self):
        result = smart_layout.format_document("女儿的合租室友非要带她男朋友借住一晚。", {"columns": 17})
        self.assertFalse(result["text"].startswith((" ", "\u3000")))
        self.assertEqual(result["visual_lines"][0]["indent"], 2)
        self.assertEqual(result["visual_lines"][1]["indent"], 0)

    def test_disabled_preview_matches_basic_cleanup(self):
        source = "　　我推开门，看见门口站着一个人，手里还握着手机。\n\n　　后续！！"
        result = smart_layout.format_document(source, {"enabled": False, "columns": 17})
        self.assertEqual(result["text"], "我推开门，看见门口站着一个人，手里还握着手机。\n后续！！")
        self.assertEqual(result["processed_lines"], 0)

    def test_combining_marks_and_emoji_are_not_lost(self):
        source = "她看到👩‍👧和Cafe\u0301，然后说：“我们回家。”"
        result = smart_layout.format_document(source, {"columns": 13})
        self.assertEqual(result["text"].replace("\n", ""), source)


if __name__ == "__main__":
    unittest.main()
