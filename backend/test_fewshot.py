import io
import unittest
from unittest.mock import patch

from PIL import Image

from fewshot import predict


def jpg(color: tuple[int, int, int]) -> bytes:
    image = Image.new("RGB", (12, 12), color)
    output = io.BytesIO()
    image.save(output, format="JPEG")
    return output.getvalue()


class MeanColorEncoder:
    def run(self, output_names, feeds):
        return [feeds["images"].mean(axis=(2, 3))]


class FewshotTests(unittest.TestCase):
    def test_transductive_prediction_and_one_query_fallback(self):
        colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (255, 0, 255)]
        support = [jpg(color) for color in colors]
        labels = ["red", "green", "blue", "yellow", "magenta"]
        query = [(f"{label}.jpg", jpg(color)) for label, color in zip(labels, colors)]
        with patch("fewshot._session", return_value=MeanColorEncoder()):
            result = predict("calibrated", support, labels, query)
            self.assertEqual([item["predicted_class"] for item in result["predictions"]], labels)
            self.assertTrue(result["transductive"])
            self.assertGreater(result["adapted_query_count"], 0)
            single = predict("calibrated", support, labels, query[:1])
        self.assertFalse(single["transductive"])
        self.assertIn("少于 5 张", single["calibration_warning"])

    def test_invalid_support_is_rejected_before_model_load(self):
        with self.assertRaisesRegex(ValueError, "five support classes"):
            predict("calibrated", [jpg((0, 0, 0))], ["one"], [("q.jpg", jpg((1, 1, 1)))])

    def test_model_status_is_safe_without_exported_weights(self):
        from fewshot import model_status
        status = model_status()
        self.assertIn("models", status)
        self.assertEqual(status["available"], any(status["models"].values()))


if __name__ == "__main__":
    unittest.main()
