import numpy as np
from tensorflow.keras.models import load_model
from tensorflow.keras.preprocessing import image
import tensorflow as tf
import cv2
import os
import shutil


class PredictionPipeline:
    def __init__(self, filename):
        self.filename = filename
        self.last_prediction = None

        # Load classifier 
        model_path = "model/model.h5"
        if not hasattr(PredictionPipeline, "model"):
            PredictionPipeline.model = load_model(model_path)

        self.model = PredictionPipeline.model


    #  STAGE-1: Check if image is actually a kidney ct
    def is_kidney_ultrasound(self, img):

        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        edges = cv2.Canny(gray, 30, 80)
        edge_ratio = np.sum(edges > 0) / edges.size

        if edge_ratio < 0.05 or edge_ratio > 0.45:
            return False

        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        sat = hsv[:, :, 1]
        sat_mean = np.mean(sat)

        if sat_mean > 60:    
            return False

        brightness = np.mean(gray)
        if brightness > 180: 
            return False

        return True


 
    # Grad-CAM
    def generate_gradcam(self, layer_name="block5_conv3"):
        model = self.model

        orig = cv2.imread(self.filename)
        orig = cv2.cvtColor(orig, cv2.COLOR_BGR2RGB)
        oh, ow = orig.shape[:2]

        resized = cv2.resize(orig, (224, 224))
        x = np.expand_dims(resized / 255.0, axis=0)

        preds = model.predict(x)
        pred_idx = np.argmax(preds[0])

        grad_model = tf.keras.models.Model(
            [model.inputs],
            [model.get_layer(layer_name).output, model.output]
        )

        with tf.GradientTape() as tape:
            conv_outputs, predictions = grad_model(x)
            loss = predictions[:, pred_idx]

        grads = tape.gradient(loss, conv_outputs)[0]
        weights = tf.reduce_mean(grads, axis=(0, 1))

        cam = np.zeros(conv_outputs[0].shape[0:2], dtype=np.float32)

        for i, w in enumerate(weights):
            cam += w * conv_outputs[0][:, :, i]

        cam = np.maximum(cam, 0)
        cam /= (cam.max() + 1e-8)

        heatmap = cv2.resize(cam, (ow, oh))

        gray = cv2.cvtColor(orig, cv2.COLOR_RGB2GRAY)
        _, mask = cv2.threshold(gray, 10, 255, cv2.THRESH_BINARY)
        heatmap *= (mask.astype("float32") / 255.0)
        heatmap /= (heatmap.max() + 1e-8)

        heatmap_color = cv2.applyColorMap(
            np.uint8(255 * heatmap), cv2.COLORMAP_JET
        )
        heatmap_color = cv2.cvtColor(heatmap_color, cv2.COLOR_BGR2RGB)

        alpha = 0.45 if self.last_prediction == "Tumor" else 0.25
        blended = cv2.addWeighted(orig, 1 - alpha, heatmap_color, alpha, 0)

        os.makedirs("static", exist_ok=True)
        out_path = os.path.join("static", "gradcam_result.jpg")
        cv2.imwrite(out_path, cv2.cvtColor(blended, cv2.COLOR_RGB2BGR))

        return out_path

    #  MAIN PREDICTION
    def predict(self):
        model = self.model

        # Load original image
        img_bgr = cv2.imread(self.filename)
        img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)

        #  CHECK IF VALID KIDNEY ct one
        if not self.is_kidney_ultrasound(img_bgr):
            return [{
                "prediction": "Invalid",
                "confidence": "0%",
                "gradcam_path": None,
                "original_image_path": None,
                "report": {
                    "prediction": "Invalid Image",
                    "confidence": "0%",
                    "note": "This does not appear to be a kidney ultrasound image.",
                    "recommendation": "Please upload a valid kidney ultrasound scan."
                }
            }]

        # Preprocess
        img = cv2.resize(img_rgb, (224, 224))
        img = img.astype("float32") / 255.0
        img = np.expand_dims(img, axis=0)

        preds = model.predict(img)
        confidence = float(np.max(preds)) * 100
        cls = np.argmax(preds)

        prediction = "Tumor" if cls == 1 else "Normal"
        self.last_prediction = prediction

        # Save original
        os.makedirs("static", exist_ok=True)
        orig_path = "static/original.jpg"
        shutil.copy(self.filename, orig_path)

        # Generate heatmap only for tumor
        gradcam_path = None
        if prediction == "Tumor":
            gradcam_path = self.generate_gradcam()

        # Report
        report_data = {
            "prediction": prediction,
            "confidence": f"{confidence:.2f}%",
            "note": (
                "Possible kidney abnormality detected."
                if prediction == "Tumor"
                else "Kidney appears normal."
            ),
            "recommendation": (
                "Consult a radiologist."
                if prediction == "Tumor"
                else "Routine monitoring recommended."
            )
        }

        return [{
            "prediction": prediction,
            "confidence": f"{confidence:.2f}%",
            "gradcam_path": gradcam_path,
            "original_image_path": orig_path,
            "report": report_data
        }]
