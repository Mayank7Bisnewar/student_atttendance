"""Interactive Live Camera Face Detection and Recognition.

Features:
1. Deep-Learning Multi-Student Detection & 5-Point Landmarks (InsightFace / SCRFD / ArcFace).
2. Live Identity Recognition: Matches faces against enrolled students in real-time.
3. Instant Enrollment: Press 's' to capture the current face and register a student's name.
4. Auto-loads all enrolled students from 'storage/enrolled_faces/'.
Press 'q' or 'ESC' to exit.
"""

from pathlib import Path
import sys
import time
import cv2

from app.services.cv.detector import FaceDetector
from app.services.cv.face_registry import FaceRegistry


def auto_enroll_photos_in_directory(registry: FaceRegistry, detector: FaceDetector) -> int:
    """Auto-computes embeddings for any .jpg/.png photos dropped into the enrolled_faces folder."""
    supported_extensions = ("*.jpg", "*.jpeg", "*.png", "*.webp")
    new_enrolled = 0

    for ext in supported_extensions:
        for img_path in registry.storage_dir.glob(ext):
            name = img_path.stem
            # If already enrolled with .npy embedding, skip
            if name in registry.enrolled:
                continue

            img = cv2.imread(str(img_path))
            if img is None:
                continue

            faces = detector.detect(img)
            if faces and faces[0].embedding is not None:
                registry.enroll(name=name, embedding=faces[0].embedding, face_crop=None)
                new_enrolled += 1
                print(f"-> Auto-enrolled '{name}' from photo: {img_path.name}")

    return new_enrolled


def main() -> None:
    print("=" * 65)
    print("  Smart Attendance - Live Face Recognition & Identity System")
    print("=" * 65)
    print("-> Initializing Deep Learning Engine (InsightFace / ArcFace)...")
    detector = FaceDetector(mode="insightface")
    print(f"-> Detector Engine: {detector.mode.upper()}")

    # Initialize Face Registry
    registry = FaceRegistry(storage_dir="storage/enrolled_faces", match_threshold=0.50)
    auto_enroll_photos_in_directory(registry, detector)

    enrolled_count = len(registry.enrolled)
    print(f"-> Enrolled Identities in Gallery: {enrolled_count}")
    if enrolled_count > 0:
        names_preview = ", ".join(list(registry.enrolled.keys())[:5])
        print(f"   Known persons: {names_preview}")
    else:
        print("   (No faces enrolled yet. Press 's' while in front of the camera to enroll!)")

    print("\n-> Opening default webcam (Camera 0)...")
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("ERROR: Could not open camera. Please grant camera permission to Terminal/IDE in Mac Settings.")
        sys.exit(1)

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

    window_name = "Live Attendance: Recognition & Enrollment (Press 's' to Enroll, 'q' to Quit)"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(window_name, 1024, 576)

    print("\n[READY] Camera is streaming live!")
    print("Commands:")
    print("  - Press 's' or 'r': Enroll / Register the face on screen with a name")
    print("  - Press 'q' or ESC: Quit\n")

    prev_time = time.monotonic()
    fps = 0.0

    while True:
        ret, frame = cap.read()
        if not ret or frame is None:
            time.sleep(0.02)
            continue

        # Smooth FPS calculation
        current_time = time.monotonic()
        fps = 0.9 * fps + 0.1 * (1.0 / max(1e-4, current_time - prev_time))
        prev_time = current_time

        # Detect faces and extract 512-D ArcFace embeddings
        faces = detector.detect(frame)

        # Draw Top HUD Banner
        hud_bg = (30, 30, 30)
        cv2.rectangle(frame, (0, 0), (frame.shape[1], 55), hud_bg, cv2.FILLED)

        status_text = f"DETECTED: {len(faces)} | ENROLLED: {len(registry.enrolled)} STUDENTS | FPS: {fps:.1f}"
        cv2.putText(frame, status_text, (20, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(frame, "[s] Enroll Face  |  [q] Quit", (frame.shape[1] - 300, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 1, cv2.LINE_AA)

        for face in faces:
            x, y, w, h = face.x, face.y, face.width, face.height

            # Match face embedding against enrolled gallery
            name, similarity = registry.identify(face.embedding)
            is_recognized = name != "Unknown"

            # Color scheme: Bright Green if recognized, Orange/Red if unknown
            box_color = (0, 220, 0) if is_recognized else (0, 100, 255)

            # Draw bounding box
            cv2.rectangle(frame, (x, y), (x + w, y + h), box_color, 2)

            # Prepare label text
            if is_recognized:
                label = f"{name} ({int(similarity * 100)}% match)"
            else:
                label = "Unknown (Press 's' to Save)"

            # Draw label background
            (label_w, label_h), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
            cv2.rectangle(
                frame,
                (x, max(55, y - label_h - 10)),
                (x + label_w + 12, max(55, y)),
                box_color,
                cv2.FILLED,
            )
            cv2.putText(
                frame,
                label,
                (x + 6, max(70, y - 6)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 0, 0) if is_recognized else (255, 255, 255),
                2,
                cv2.LINE_AA,
            )

            # Draw 5 facial landmarks
            for pt in face.landmarks:
                px, py = int(pt[0]), int(pt[1])
                cv2.circle(frame, (px, py), 3, (0, 255, 255), -1)

        cv2.imshow(window_name, frame)

        key = cv2.waitKey(1) & 0xFF
        if key in (ord("q"), ord("Q"), 27):
            print("\nClosing recognition test.")
            break

        # Press 's' or 'r' to enroll the face currently seen
        if key in (ord("s"), ord("S"), ord("r"), ord("R")):
            if not faces:
                print("\n[!] No face detected in front of the camera to enroll.")
                continue

            # Pick the largest/clearest face in the frame
            target_face = max(faces, key=lambda f: f.width * f.height)
            if target_face.embedding is None:
                print("\n[!] Could not extract 512-D embedding for this face. Try repositioning.")
                continue

            # Crop face for thumbnail storage
            pad = 20
            fy1 = max(0, target_face.y - pad)
            fy2 = min(frame.shape[0], target_face.y + target_face.height + pad)
            fx1 = max(0, target_face.x - pad)
            fx2 = min(frame.shape[1], target_face.x + target_face.width + pad)
            face_crop = frame[fy1:fy2, fx1:fx2].copy()

            # Temporarily show enrollment prompt on frame
            cv2.putText(
                frame,
                "ENROLLING... LOOK AT TERMINAL TO TYPE NAME",
                (30, frame.shape[0] - 30),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.75,
                (0, 255, 255),
                2,
                cv2.LINE_AA,
            )
            cv2.imshow(window_name, frame)
            cv2.waitKey(100)

            print("\n" + "=" * 50)
            print("  FACE ENROLLMENT")
            print("=" * 50)
            try:
                name_input = input("-> Enter Student / Person Name (e.g. Mayank): ").strip()
            except (EOFError, KeyboardInterrupt):
                name_input = ""

            if name_input:
                success = registry.enroll(name=name_input, embedding=target_face.embedding, face_crop=face_crop)
                if success:
                    print(f"[SUCCESS] '{name_input}' enrolled! Live recognition updated.")
                else:
                    print("[!] Failed to enroll identity.")
            else:
                print("[!] Enrollment cancelled (empty name).")
            print("=" * 50 + "\n")

    cap.release()
    cv2.destroyAllWindows()
    print("Camera released. Face recognition test ended.")


if __name__ == "__main__":
    main()
