#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import os
import ssl
import time
import paho.mqtt.client as mqtt


# =====================================================
# IoTDA 配置
# =====================================================
DEVICE_ID = os.environ.get("IOTDA_DEVICE_ID", "")
IOTDA_USERNAME = os.environ.get("IOTDA_USERNAME", DEVICE_ID)
IOTDA_PASSWORD = os.environ.get("IOTDA_PASSWORD", "")
IOTDA_CLIENT_ID = os.environ.get("IOTDA_CLIENT_ID", "")
IOTDA_MQTT_HOST = os.environ.get("IOTDA_MQTT_HOST", "")
IOTDA_MQTT_PORT = 8883


# =====================================================
# 本地 MQTT
# =====================================================
LOCAL_MQTT_BROKER = "localhost"
LOCAL_MQTT_PORT = 1883
ESP32_CMD_TOPIC = "esp32/pump3/cmd"


# =====================================================
# 本地MQTT客户端
# =====================================================
local_mqtt = mqtt.Client(
    client_id="raspi_local_pump3",
    callback_api_version=mqtt.CallbackAPIVersion.VERSION2
)


# =====================================================
# 发送给ESP32
# =====================================================
def send_pump_command(value):
    """
    IoTDA:
    1 开启
    0 关闭
    转换:
    on/off
    """
    if value == 1:
        cmd = "on"
    elif value == 0:
        cmd = "off"
    else:
        print("? 无效水泵值:", value)
        return False

    result = local_mqtt.publish(
        ESP32_CMD_TOPIC,
        cmd,
        qos=1
    )

    if result.rc == mqtt.MQTT_ERR_SUCCESS:
        print("?? MQTT发送ESP32:", ESP32_CMD_TOPIC, cmd)
        return True
    else:
        print("? MQTT发送失败:", result.rc)
        return False


# =====================================================
# IoTDA命令回复
# =====================================================
def reply_command(client, request_id, success=True):
    topic = (
        f"$oc/devices/{DEVICE_ID}/sys/"
        f"commands/response/request_id={request_id}"
    )

    if success:
        payload = {
            "result_code": 0,
            "response_name": "COMMAND_RESPONSE",
            "paras": {
                "result": "success"
            }
        }
    else:
        payload = {
            "result_code": 1,
            "response_name": "COMMAND_RESPONSE",
            "paras": {
                "result": "failed"
            }
        }

    client.publish(
        topic,
        json.dumps(payload),
        qos=1
    )
    print("? IoTDA命令回复:", request_id)


# =====================================================
# IoTDA收到命令
# =====================================================
def on_iotda_message(client, userdata, msg):
    try:
        payload = json.loads(
            msg.payload.decode("utf-8")
        )

        print("\n?? IoTDA命令:", payload)
        topic = msg.topic
        request_id = None

        if "request_id=" in topic:
            request_id = topic.split("request_id=")[1]

        print("request_id:", request_id)

        paras = payload.get(
            "paras",
            {}
        )

        # IoTDA参数名称
        pump_switch = paras.get(
            "水泵开关"
        )

        print("水泵控制值:", pump_switch)

        if pump_switch == "1开始浇水":
            ok = send_pump_command(1)
        elif pump_switch == "0停止浇水":
            ok = send_pump_command(0)
        else:
            print("? 未知枚举值:", pump_switch)
            ok = False

        if request_id:
            reply_command(
                client,
                request_id,
                ok
            )

    except Exception as e:
        print("? 命令处理异常:", e)


# =====================================================
# IoTDA连接
# =====================================================
def on_connect(
        client,
        userdata,
        flags,
        rc,
        properties=None
):
    if rc == 0:
        print("? IoTDA MQTT连接成功")
        topic = (
            f"$oc/devices/{DEVICE_ID}/sys/commands/#"
        )
        client.subscribe(
            topic,
            qos=1
        )
        print("?? 已订阅:", topic)
    else:
        print("? IoTDA连接失败:", rc)


# =====================================================
# 初始化
# =====================================================
def init():
    # 本地MQTT
    local_mqtt.connect(
        LOCAL_MQTT_BROKER,
        LOCAL_MQTT_PORT,
        60
    )
    local_mqtt.loop_start()
    print("本地MQTT连接成功")

    # IoTDA MQTT
    client = mqtt.Client(
        client_id=IOTDA_CLIENT_ID,
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2
    )
    client.username_pw_set(
        IOTDA_USERNAME,
        IOTDA_PASSWORD
    )
    client.tls_set(
        cert_reqs=ssl.CERT_REQUIRED
    )
    client.on_connect = on_connect
    client.on_message = on_iotda_message

    client.connect(
        IOTDA_MQTT_HOST,
        IOTDA_MQTT_PORT,
        60
    )

    return client


# =====================================================
# 主程序
# =====================================================
if __name__ == "__main__":
    print("===== IoTDA Pump3 Control Start =====")
    iotda = init()

    try:
        iotda.loop_forever()
    except KeyboardInterrupt:
        print("停止服务")
        iotda.disconnect()
        local_mqtt.disconnect()