"""Finds the face in one video frame and returns its points, head pose and expressions."""
from pathlib import Path

import cv2
import mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision

MODEL = Path(__file__).parent / "models" / "face_landmarker.task"


class FaceTracker:
    def __init__(self):
        options = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODEL)),
            # VIDEO mode follows the face between frames instead of
            # searching the whole image again each time.
            running_mode=vision.RunningMode.VIDEO,
            num_faces=1,
            output_facial_transformation_matrixes=True,
            output_face_blendshapes=True,
        )
        self._landmarker = vision.FaceLandmarker.create_from_options(options)

    def track(self, frame_bgr, timestamp_ms):
        """Return (points, head, expressions).

        points: 478 [x, y] pairs from 0 to 1, or an empty list if no face.
        head: 4x4 matrix with the head's rotation and position, or None.
        expressions: name -> score from 0 to 1, such as eyeSquintLeft.
        """
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = self._landmarker.detect_for_video(image, timestamp_ms)
        if not result.face_landmarks or not result.facial_transformation_matrixes:
            return [], None, {}
        points = [[p.x, p.y] for p in result.face_landmarks[0]]
        expressions = {c.category_name: c.score for c in result.face_blendshapes[0]}
        return points, result.facial_transformation_matrixes[0], expressions

    def close(self):
        self._landmarker.close()
