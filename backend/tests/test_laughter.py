import unittest

from backend.laughter import laughter_events
from backend.moments import select_moments


def speech(start, end, text):
    return {"start_ms": start, "end_ms": end, "text": text}


class LaughterSelectionTests(unittest.TestCase):
    def test_detects_a_sustained_laugh_and_rejects_a_weak_single_frame(self):
        frames = [(20_000, .49), (20_480, .42), (21_440, .56), (60_000, .37)]
        reactions = laughter_events(frames, 100_000)
        self.assertEqual(len(reactions), 1)
        self.assertEqual(reactions[0]["start_ms"], 20_000)
        self.assertEqual(reactions[0]["peak_ms"], 21_440)
        self.assertEqual(reactions[0]["sustained_ms"], 1440)

    def test_funny_keeps_setup_and_punchline_until_the_laugh_ends(self):
        segments = [
            speech(11_000, 13_300, "Dulu gue pernah salah masuk kelas."),
            speech(13_500, 16_200, "Gue duduk paling depan bawa buku."),
            speech(17_500, 19_800, "Ternyata itu rapat wali murid."),
        ]
        reactions = laughter_events([(20_000, .53), (20_480, .60), (21_440, .48), (60_000, .98)], 90_000)
        moments = select_moments(segments, reactions, 90_000, "funny")
        self.assertEqual(len(moments), 1)
        self.assertLessEqual(moments[0]["start_ms"], 11_000)
        self.assertGreaterEqual(moments[0]["end_ms"], reactions[0]["end_ms"])
        self.assertIn("salah masuk kelas", moments[0]["label"])
        self.assertNotIn("wali murid", moments[0]["label"])
        self.assertEqual(select_moments(segments, [], 90_000, "funny"), [])

    def test_random_uses_words_within_first_three_seconds(self):
        opening = speech(1000, 6300, "Bayangin ada kambing pakai helm. Terus ternyata dia mau ngojek.")
        opening["words"] = [
            speech(1000, 1430, "Bayangin"), speech(1430, 1760, " ada"), speech(1760, 2170, " kambing"),
            speech(2170, 2610, " pakai"), speech(2610, 3100, " helm."), speech(4400, 4700, " Terus"),
            speech(4700, 5160, " ternyata"), speech(5160, 5550, " dia"), speech(5550, 5800, " mau"),
            speech(5800, 6300, " ngojek."),
        ]
        segments = [opening, speech(7200, 8600, "Penumpangnya minta turunin tarif.")]
        reactions = laughter_events([(8900, .42), (9380, .44), (9860, .35)], 15_000)
        moments = select_moments(segments, reactions, 15_000, "random")
        self.assertEqual(len(moments), 1)
        self.assertEqual(moments[0]["label"], "Bayangin ada kambing pakai helm.")
        self.assertLessEqual(moments[0]["start_ms"], 1000)
        self.assertGreaterEqual(moments[0]["end_ms"], reactions[0]["end_ms"])

        delayed = {**opening, "words": [speech(1000, 1250, " Ya"), *opening["words"][5:]]}
        self.assertEqual(select_moments([delayed, segments[1]], reactions, 15_000, "random"), [])


if __name__ == "__main__":
    unittest.main()
