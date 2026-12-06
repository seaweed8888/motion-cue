idf_component_register(
    SRCS "app_main.cpp" "main.cpp" "imu.cpp" "segmenter.cpp"
         "features.cpp" "classifier.cpp" "control_mode.cpp" "mqtt_client.cpp"
    INCLUDE_DIRS "../include"
    REQUIRES freertos log esp_driver_i2c esp_timer esp_driver_uart esp_driver_usb_serial_jtag vfs
)
target_compile_features(${COMPONENT_LIB} PUBLIC cxx_std_17)
