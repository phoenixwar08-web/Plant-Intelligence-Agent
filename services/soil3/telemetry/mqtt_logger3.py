import paho.mqtt.client as mqtt
import json
from datetime import datetime
import os
import ssl
import sys

# ======================= 配置 =======================
MQTT_BROKER = "localhost"

TOPIC_SOIL = "esp32/soil3"
TOPIC_WATER = "esp32/watering3"

LOG_DIR = "/root/water/data/soil3"
LOG_FILE = os.path.join(LOG_DIR, "soil3.csv")
LOG_FILE2 = os.path.join(LOG_DIR, "water_test_soil3.csv")
os.makedirs(LOG_DIR, exist_ok=True)

water_events = []      
last_soil_time = None  

# ======================= IoTDA =======================

IOTDA_HOST = os.environ.get("IOTDA_HOST", "")

IOTDA_PORT = 8883

IOTDA_DEVICE_ID = os.environ.get("IOTDA_DEVICE_ID", "")

IOTDA_USERNAME = IOTDA_DEVICE_ID

IOTDA_PASSWORD = os.environ.get("IOTDA_PASSWORD", "")

IOTDA_CLIENT_ID = os.environ.get("IOTDA_CLIENT_ID", "")


def parse_dt(tstr):
    return datetime.strptime(tstr, "%Y-%m-%d %H:%M:%S")

def optional_float(value):
    """Return a finite numeric value, or None when the sensor field is absent."""
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None

def write_csv(file_path, line):
    write_header = not os.path.exists(file_path) or os.path.getsize(file_path) == 0
    with open(file_path, "a", encoding="utf-8-sig") as f:
        if write_header:
            f.write("接收时间,设备ID,温度(°C),湿度(%),电导率,是否浇水,光照(lux),浇水秒数\n")
        f.write(line)

def connect_iotda():

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=IOTDA_CLIENT_ID
    )

    client.username_pw_set(
        IOTDA_USERNAME,
        IOTDA_PASSWORD
    )

    client.tls_set(cert_reqs=ssl.CERT_NONE)
    client.tls_insecure_set(True)

    client.connect(
        IOTDA_HOST,
        IOTDA_PORT,
        60
    )

    client.loop_start()

    return client


# ======================= MQTT 回调 =======================
def on_connect(client, userdata, flags, rc):
    print("MQTT 连接成功:", rc)
    client.subscribe(TOPIC_SOIL)
    client.subscribe(TOPIC_WATER)


def on_message(client, userdata, msg):
    global last_soil_time, water_events

    payload = msg.payload.decode("utf-8")
    data = json.loads(payload)
    topic = msg.topic

    # ========== ① 水泵端事件 ==========
    if topic == TOPIC_WATER:
        w_time = parse_dt(data["time"])
        sec = data["watering_sec"]
        water_events.append({"time": w_time, "sec": sec})
        print(f"收到浇水事件: {w_time} +{sec}s")
        return

    # ========== ② soil 数据 ==========
    if topic == TOPIC_SOIL:
        

        soil_time = parse_dt(data["time"])
        
        if last_soil_time is not None and soil_time == last_soil_time:
          print("重复数据，跳过:", soil_time)
          return
        print(f"\n收到 soil: {soil_time}")

        # ---------- 定义窗口 ----------
        if last_soil_time is None:
            window_start = None
            window_end = soil_time
        else:
            window_start = last_soil_time
            window_end = soil_time

        print(f"窗口：{window_start} → {window_end}")

        # ---------- 计算浇水秒数 ----------
        total_sec = 0
        remain = []

        for ev in water_events:
            if window_start is None:
                if ev["time"] <= window_end:
                    total_sec += ev["sec"]
                else:
                    remain.append(ev)
            else:
                if window_start < ev["time"] <= window_end:
                    total_sec += ev["sec"]
                else:
                    remain.append(ev)

        water_events = remain
        watering_flag = 1 if total_sec > 0 else 0

        print(f"总浇水秒数: {total_sec}s, 是否浇水={watering_flag}")

        # ---------- 写入 CSV ----------
        recv_time = datetime.now().strftime("%Y/%m/%d %H:%M:%S")

        device_id = data.get("device_id", "")
        temp = data.get("temp", "")
        hum = data.get("humidity", "")
        ec = data.get("ec", "")
        lux = data.get("lux", "")
        air_humidity = data.get("air_humidity", "")

        line = f"{recv_time},{device_id},{temp},{hum},{ec},{watering_flag},{lux},{total_sec},{air_humidity}\n"

        write_csv(LOG_FILE, line)
        write_csv(LOG_FILE2, line)
        
        print("写入 CSV1:", LOG_FILE)
        print("写入 CSV2:", LOG_FILE2)

        last_soil_time = soil_time

        properties = {
            "是否浇水": watering_flag,
            "浇水秒数": total_sec,
        }
        numeric_properties = (
            ("温度", temp),
            ("湿度", hum),
            ("电导率", ec),
            ("光照", lux),
            ("空气湿度", air_humidity),
        )
        missing_properties = []
        for name, raw_value in numeric_properties:
            value = optional_float(raw_value)
            if value is None:
                missing_properties.append(name)
            else:
                properties[name] = value
        if missing_properties:
            print("IoTDA 跳过缺失或非法属性:", ",".join(missing_properties))

        iotda_payload = {
            "services": [{
                "service_id": "EnvironmentService",
                "properties": properties
            }]
        }
        topic = (
            "$oc/devices/"
            + IOTDA_DEVICE_ID
            + "/sys/properties/report"
        )

        result = iotda_client.publish(
            topic,
            json.dumps(iotda_payload, ensure_ascii=False),
            qos=1
        )

        print("IoTDA 上报:", result.rc)



# ======================= 启动 MQTT 循环（关键） =======================
iotda_client = connect_iotda()

sys.path.insert(0, "/root/water/archive/legacy/iot_source_history")
from iot_agent.embedded import install_embedded_agent

# DISABLED(cloud-agent-off 2026-09-15): phase3_cloud_agent = install_embedded_agent(
# DISABLED(cloud-agent-off 2026-09-15):     iotda_client,
# DISABLED(cloud-agent-off 2026-09-15):     "soil3",
# DISABLED(cloud-agent-off 2026-09-15):     command_enabled=False,
# DISABLED(cloud-agent-off 2026-09-15): )

print("IoTDA 已连接")



client = mqtt.Client()
client.on_connect = on_connect
client.on_message = on_message

print("程序已启动，等待 MQTT 消息中...")

client.connect(MQTT_BROKER, 1883, 60)
client.loop_forever()   # <<<<<< 这个让脚本永不退出
