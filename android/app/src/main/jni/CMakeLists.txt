cmake_minimum_required(VERSION 3.18.1)
project("bthid" C)

# Librería nativa para dispositivo Bluetooth HID virtual
add_library(bthid SHARED bt_hid.c)

# Linkear librerías necessary
find_library(log-lib log)
target_link_libraries(bthid ${log-lib})

# Flags de compilación
target_compile_options(bthid PRIVATE -Wall -Wextra -O2)