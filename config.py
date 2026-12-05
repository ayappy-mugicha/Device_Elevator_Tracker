from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path

# プロジェクトのルートディレクトリを指定
BASE_DIR = Path(__file__).resolve().parent

class Settings(BaseSettings):
    """ 環境変数を管理するためのPydanticモデル """

    # MQTT接続情報
    MQTT_HOST: str
    MQTT_PORT: int
    MQTT_TOPIC: str
    # tailnet 内の mosquitto に入るためのユーザー（サーバー側 ADR-0006）。空なら匿名で接続する
    MQTT_USERNAME: str = ""
    MQTT_PASSWORD: str = ""
    DEVICE_ID: str
    CAMERA_ID: int
    YOLO_AI_MODEL_PASS: str
    ELEVATOR_AI_MODEL_PASS: str
    # 送信の判定（ADR-0007）
    HEARTBEAT_SECONDS: int = 60
    FLOOR_CONFIRM_FRAMES: int = 3
    DIRECTION_CONFIRM_FRAMES: int = 3
    OCCUPANCY_HOLD_SECONDS: float = 3.0
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"), # .envファイルの場所を指定
        extra='ignore' # 定義されていない環境変数があっても無視する
    )

# 設定をアプリケーション全体で利用できるようにインスタンス化
settings = Settings()
