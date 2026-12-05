import cv2
import pandas as pd
import time
import mqtt_pub
import config
import people_counter
import send_filter
from datetime import datetime
from ultralytics import YOLO

def setup_camera():
    cap = cv2.VideoCapture(config.settings.CAMERA_ID)
    # カメラの解像度設定
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    return cap

def detect_objects(frame, model):
    # imgsz=320で軽量化。conf=0.6で誤検出を抑制
    results = model(frame, imgsz=320, verbose=False, conf=0.6)

    if results[0].boxes is None or len(results[0].boxes) == 0:
        return pd.DataFrame(), results[0]

    # 検出結果をPandas DataFrameに変換
    df = pd.DataFrame(results[0].boxes.data.cpu().numpy(), columns=[
                      'xmin', 'ymin', 'xmax', 'ymax', 'confidence', 'class'])
    return df, results[0]



def main():
    print("--- 🚀 リアルタイム監視システム起動 ---")
    try:
        # モデルの読み込み
        model_people = YOLO(config.settings.YOLO_AI_MODEL_PASS)
        model_elevator = YOLO(config.settings.ELEVATOR_AI_MODEL_PASS)
        print("✅ モデルのロードに成功しました")
    except Exception as e:
        print(f"❌ エラー: {e}")
        return

    cap = setup_camera()
    occupancy = people_counter.LineOccupancyCounter.from_yaml()
    print(
        "人数は検知ラインの跨ぎで数えます。"
        f" 乗車方向={occupancy.enter_direction}"
        "（空のかごで起動してください）"
    )

    settings = config.settings
    publisher = mqtt_pub.StatusPublisher(
        None,
        settings.MQTT_TOPIC,
        settings.DEVICE_ID,
        heartbeat_seconds=settings.HEARTBEAT_SECONDS,
    )
    # つながるたびに全状態を送り直す。ブローカーに届かなくても落ちずに再試行する。
    publisher.client = mqtt_pub.connect_mqtt_publisher(settings, on_reconnect=publisher.mark_resend)
    state_filter = send_filter.StateFilter(
        floor_confirm_frames=settings.FLOOR_CONFIRM_FRAMES,
        direction_confirm_frames=settings.DIRECTION_CONFIRM_FRAMES,
        occupancy_hold_seconds=settings.OCCUPANCY_HOLD_SECONDS,
    )


    # ログの見出しを表示

    print("\n" + "-" * 60)
    print(f"{'時刻':<10} | {'乗車人数':<24} | {'表示内容':<15} | {'方向'} | {'確信度'}")
    print("-" * 60)

    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break

        # --- AI検出実行 ---
        df_elevator, res_e = detect_objects(frame, model_elevator)

        # 1. 人数はライン跨ぎの累積（その場に映っている人数ではない）
        frame_h, frame_w = frame.shape[:2]
        results_p = model_people.track(
            frame,
            imgsz=320,
            verbose=False,
            conf=0.6,
            classes=[0],
            persist=True,
            tracker="bytetrack.yaml",
        )
        res_p = results_p[0]
        centers = []
        track_ids = []
        detected = 0
        if res_p.boxes is not None and len(res_p.boxes) > 0:
            xyxy = res_p.boxes.xyxy.cpu().numpy()
            detected = len(xyxy)
            if res_p.boxes.id is not None:
                for box, track_id in zip(xyxy, res_p.boxes.id.cpu().numpy()):
                    centers.append((
                        float((box[0] + box[2]) / 2) / frame_w,
                        float((box[1] + box[3]) / 2) / frame_h,
                    ))
                    track_ids.append(int(track_id))
        count_state = occupancy.update(centers, track_ids)
        people_count = count_state["occupancy"]
        # 2. エレベーター情報の取得（数字と矢印の両方に対応）
        elevator_floor = 0
        direction = 0
        max_conf = 0.0

        if not df_elevator.empty:
            # 全ての検出結果をループでチェックする
            for _, row in df_elevator.iterrows():
                class_id = int(row['class'])
                label = model_elevator.names[class_id]
                conf = row['confidence']

                # スコアが一番高いものをログ用の確信度にする
                if conf > max_conf:
                    max_conf = conf

                # ラベルが数字（'9','10'など）か判定
                if label.isdigit():
                    elevator_floor = label.strip()
                # ラベルが矢印（'up','down'）か判定
                elif label in ['up', 'down']:
                    direction = label


        # 3. ターミナルへのログ出力
        now = datetime.now()
        now_str = now.strftime(f"%Y/%m/%d  %H:%M:%S")
        count_text = (
            f"乗車{people_count} IN{count_state['entered']} "
            f"OUT{count_state['exited']} 検出{detected}"
        )
        print(f"{now_str} | {count_text} | {elevator_floor} | {direction} | {max_conf:.2f}")

        # 毎フレームは送らない。確定した状態が変わったときと、60 秒ごとのハートビートだけ送る。
        # 矢印が無いフレームは停止として扱う（F-12）。
        now_ts = time.time()
        state = state_filter.update(
            int(elevator_floor),
            mqtt_pub._direction_to_byte(direction),
            people_count,
            now_ts,
        )
        publisher.publish(state, now=now_ts)

        # 表示用のテキストを合成（例: "9 up"）
        # display_floor = f"{elevator_floor} ".strip()
    #     # 4. 画面描画
    #     # 人物の検出枠を描画
    #     annotated_frame = res_p.plot()
    #     # エレベーター（数字・矢印）の検出枠を上書き描画
    #     if not df_elevator.empty:
    #         annotated_frame = res_e.plot(img=annotated_frame)

    #     # 左上に情報を表示
    #     info_text = f"People: {people_count}  Floor: {display_floor} direction: {direction}"
    #     cv2.putText(annotated_frame, info_text, (20, 40),
    #                 cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)

    #     # 5. ウィンドウ表示
    #     cv2.imshow("Real-time AI Monitor", annotated_frame)

    #     # 'q' キーで終了
    #     if cv2.waitKey(1) & 0xFF == ord('q'):
    #         break

    # 後片付け
    publisher.client.loop_stop()
    publisher.client.disconnect()
    cap.release()
    cv2.destroyAllWindows()
    print("\n--- 👋 システムを終了しました ---")

if __name__ == "__main__":
    main()




