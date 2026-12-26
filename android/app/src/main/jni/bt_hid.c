/**
 * bt_hid.c — Bluetooth HID Gamepad para Android (con root)
 * 
 * Crea un dispositivo HID Bluetooth virtual que la laptop detecta
 * como un gamepad genérico. No requiere nada instalado en la laptop.
 * 
 * Flujo:
 *   1. Abre /dev/uhid (interfaz de usuario HID)
 *   2. Crea un dispositivo HID con descriptor de gamepad
 *   3. Escribe reportes HID cuando el usuario toca botones
 *   4. La laptop lo ve como "Bluetooth Gamepad" y lo usa normal
 * 
 * Compilación (en Android con NDK):
 *   $NDK/toolchains/llvm/prebuilt/*/bin/aarch64-linux-android34-clang \
 *     -shared -o libbthid.so bt_hid.c -llog
 * 
 * O vía Gradle con CMake (recomendado).
 */

#include <jni.h>
#include <android/log.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/ioctl.h>
#include <linux/uhid.h>
#include <errno.h>
#include <pthread.h>

#define LOG_TAG "BT-HID"
#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, LOG_TAG, __VA_ARGS__)
#define LOGE(...) __android_log_print(ANDROID_LOG_ERROR, LOG_TAG, __VA_ARGS__)

// ─── Descriptor HID de Gamepad ───────────────────────────────────────────
// Report ID 1: Estado del gamepad
// 
// Campos:
//   - 16 bits: Botones (bitfield)
//   - 8 bits: Hat switch (D-pad, 0-7, 8=center)
//   - 8 bits: Stick izquierdo X (0-255, center=128)
//   - 8 bits: Stick izquierdo Y (0-255, center=128)
//   - 8 bits: Stick derecho X (0-255, center=128)
//   - 8 bits: Stick derecho Y (0-255, center=128)
//   Total: 7 bytes de datos + 1 byte de report ID

static const unsigned char hid_report_desc[] = {
    0x05, 0x01,        // Usage Page (Generic Desktop)
    0x09, 0x05,        // Usage (Game Pad)
    0xA1, 0x01,        // Collection (Application)
    
    // Report ID 1
    0x85, 0x01,        //   Report ID (1)
    
    // Botones (16 bits)
    0x05, 0x09,        //   Usage Page (Button)
    0x19, 0x01,        //   Usage Minimum (1)
    0x29, 0x10,        //   Usage Maximum (16)
    0x15, 0x00,        //   Logical Minimum (0)
    0x25, 0x01,        //   Logical Maximum (1)
    0x75, 0x01,        //   Report Size (1)
    0x95, 0x10,        //   Report Count (16)
    0x81, 0x02,        //   Input (Data,Var,Abs)
    
    // Hat Switch (D-pad)
    0x05, 0x01,        //   Usage Page (Generic Desktop)
    0x09, 0x39,        //   Usage (Hat Switch)
    0x15, 0x00,        //   Logical Minimum (0)
    0x25, 0x07,        //   Logical Maximum (7)
    0x35, 0x00,        //   Physical Minimum (0)
    0x46, 0x3B, 0x01,  //   Physical Maximum (315)
    0x65, 0x00,        //   Unit (None)
    0x75, 0x04,        //   Report Size (4)
    0x95, 0x01,        //   Report Count (1)
    0x81, 0x42,        //   Input (Data,Var,Abs) — hat switch
    
    // Relleno para alinear a byte
    0x75, 0x04,        //   Report Size (4)
    0x95, 0x01,        //   Report Count (1)
    0x81, 0x01,        //   Input (Const) — padding
    
    // Stick izquierdo X
    0x05, 0x01,        //   Usage Page (Generic Desktop)
    0x09, 0x30,        //   Usage (X)
    0x15, 0x00,        //   Logical Minimum (0)
    0x26, 0xFF, 0x00,  //   Logical Maximum (255)
    0x75, 0x08,        //   Report Size (8)
    0x95, 0x01,        //   Report Count (1)
    0x81, 0x02,        //   Input (Data,Var,Abs)
    
    // Stick izquierdo Y
    0x09, 0x31,        //   Usage (Y)
    0x81, 0x02,        //   Input (Data,Var,Abs)
    
    // Stick derecho X
    0x09, 0x32,        //   Usage (Z) — usado como stick derecho X
    0x81, 0x02,        //   Input (Data,Var,Abs)
    
    // Stick derecho Y
    0x09, 0x33,        //   Usage (Rx) — usado como stick derecho Y
    0x81, 0x02,        //   Input (Data,Var,Abs)
    
    0xC0               // End Collection
};

// ─── Estado global ────────────────────────────────────────────────────────
static int uhid_fd = -1;
static struct uhid_dev uhid_dev;
static uint16_t current_buttons = 0;
static uint8_t current_hat = 0x08; // 8 = centrado
static uint8_t stick_lx = 128, stick_ly = 128;
static uint8_t stick_rx = 128, stick_ry = 128;
static pthread_mutex_t hid_mutex = PTHREAD_MUTEX_INITIALIZER;

// ─── Crear dispositivo uHID ───────────────────────────────────────────────
static int create_uhid_device(void) {
    uhid_fd = open("/dev/uhid", O_RDWR | O_CLOEXEC);
    if (uhid_fd < 0) {
        LOGE("No se pudo abrir /dev/uhid: %s", strerror(errno));
        LOGE("¿Tienes root? ¿El módulo uhid está cargado?");
        return -1;
    }

    memset(&uhid_dev, 0, sizeof(uhid_dev));
    uhid_dev.name = "PS5 Controller (Android)";
    uhid_dev.vendor = 0x1235;
    uhid_dev.product = 0xABCD;
    uhid_dev.version = 0x0100;
    uhid_dev.country = 0x00;  // Sin país específico
    uhid_dev.udata = (unsigned char *)hid_report_desc;
    uhid_dev.udatasize = sizeof(hid_report_desc);
    uhid_dev.flags = 0;  // Sin flags especiales

    // Crear el dispositivo
    if (write(uhid_fd, &uhid_dev, sizeof(uhid_dev)) != sizeof(uhid_dev)) {
        LOGE("Error creando dispositivo uHID: %s", strerror(errno));
        close(uhid_fd);
        uhid_fd = -1;
        return -1;
    }

    LOGI("Dispositivo uHID creado: PS5 Controller (Android)");
    LOGI("Descriptor HID: %zu bytes", sizeof(hid_report_desc));
    return 0;
}

// ─── Enviar reporte HID ───────────────────────────────────────────────────
static int send_hid_report(void) {
    if (uhid_fd < 0) return -1;

    struct uhid_event ev;
    memset(&ev, 0, sizeof(ev));
    ev.type = UHID_OUTPUT;  // Output report (input al host)

    // Formato del reporte:
    // [Report ID: 1 byte] [Buttons: 2 bytes] [Hat: 1 byte] 
    // [LX: 1] [LY: 1] [RX: 1] [RY: 1]
    struct {
        uint8_t report_id;
        uint8_t buttons_lo;
        uint8_t buttons_hi;
        uint8_t hat;
        uint8_t lx;
        uint8_t ly;
        uint8_t rx;
        uint8_t ry;
    } __attribute__((packed)) report = {
        .report_id = 0x01,
        .buttons_lo = (uint8_t)(current_buttons & 0xFF),
        .buttons_hi = (uint8_t)((current_buttons >> 8) & 0xFF),
        .hat = current_hat,
        .lx = stick_lx,
        .ly = stick_ly,
        .rx = stick_rx,
        .ry = stick_ry,
    };

    ev.u.output.rdata = (unsigned char *)&report;
    ev.u.output.size = sizeof(report);

    if (write(uhid_fd, &ev, sizeof(ev)) != sizeof(ev)) {
        LOGE("Error enviando reporte: %s", strerror(errno));
        return -1;
    }

    return 0;
}

// ─── JNI: Inicializar dispositivo ─────────────────────────────────────────
JNIEXPORT jint JNICALL
Java_com_ps5controller_hid_BtHidManager_nativeInit(JNIEnv *env, jobject thiz) {
    if (create_uhid_device() != 0) {
        return -1;
    }
    return 0;
}

// ─── JNI: Destruir dispositivo ────────────────────────────────────────────
JNIEXPORT void JNICALL
Java_com_ps5controller_hid_BtHidManager_nativeDestroy(JNIEnv *env, jobject thiz) {
    if (uhid_fd >= 0) {
        struct uhid_event ev;
        memset(&ev, 0, sizeof(ev));
        ev.type = UHID_DESTROY;
        write(uhid_fd, &ev, sizeof(ev));
        close(uhid_fd);
        uhid_fd = -1;
        LOGI("Dispositivo uHID destruido");
    }
}

// ─── JNI: Presionar/soltar botón ──────────────────────────────────────────
JNIEXPORT void JNICALL
Java_com_ps5controller_hid_BtHidManager_nativeSetButton(JNIEnv *env, jobject thiz,
                                                         jint button_index, jboolean pressed) {
    pthread_mutex_lock(&hid_mutex);

    if (button_index < 0 || button_index > 15) {
        pthread_mutex_unlock(&hid_mutex);
        return;
    }

    if (pressed) {
        current_buttons |= (1 << button_index);
    } else {
        current_buttons &= ~(1 << button_index);
    }

    send_hid_report();
    pthread_mutex_unlock(&hid_mutex);
}

// ─── JNI: Mover D-pad (hat switch) ────────────────────────────────────────
JNIEXPORT void JNICALL
Java_com_ps5controller_hid_BtHidManager_nativeSetHat(JNIEnv *env, jobject thiz, jint direction) {
    // direction: 0=N, 1=NE, 2=E, 3=SE, 4=S, 5=SW, 6=W, 7=NW, 8=centro
    pthread_mutex_lock(&hid_mutex);
    current_hat = (uint8_t)(direction & 0x0F);
    send_hid_report();
    pthread_mutex_unlock(&hid_mutex);
}

// ─── JNI: Mover stick izquierdo ───────────────────────────────────────────
JNIEXPORT void JNICALL
Java_com_ps5controller_hid_BtHidManager_nativeSetLeftStick(JNIEnv *env, jobject thiz,
                                                            jfloat x, jfloat y) {
    pthread_mutex_lock(&hid_mutex);

    // x, y en rango -1.0 a 1.0 → convertir a 0-255 (centro=128)
    stick_lx = (uint8_t)((x + 1.0f) * 127.5f);
    stick_ly = (uint8_t)((1.0f - y) * 127.5f);  // Y invertido

    send_hid_report();
    pthread_mutex_unlock(&hid_mutex);
}

// ─── JNI: Mover stick derecho ─────────────────────────────────────────────
JNIEXPORT void JNICALL
Java_com_ps5controller_hid_BtHidManager_nativeSetRightStick(JNIEnv *env, jobject thiz,
                                                             jfloat x, jfloat y) {
    pthread_mutex_lock(&hid_mutex);

    stick_rx = (uint8_t)((x + 1.0f) * 127.5f);
    stick_ry = (uint8_t)((1.0f - y) * 127.5f);

    send_hid_report();
    pthread_mutex_unlock(&hid_mutex);
}

// ─── JNI: Reset (soltar todo) ─────────────────────────────────────────────
JNIEXPORT void JNICALL
Java_com_ps5controller_hid_BtHidManager_nativeReset(JNIEnv *env, jobject thiz) {
    pthread_mutex_lock(&hid_mutex);

    current_buttons = 0;
    current_hat = 0x08;
    stick_lx = 128;
    stick_ly = 128;
    stick_rx = 128;
    stick_ry = 128;

    send_hid_report();
    pthread_mutex_unlock(&hid_mutex);
}