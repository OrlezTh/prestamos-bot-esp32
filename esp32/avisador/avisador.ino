#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <time.h>

// ---------- Configuración ----------
const char* WIFI_SSID  = "tu nombre de WiFi";
const char* WIFI_CLAVE = "tu clave de WiFi";

const char* SUPABASE_URL = "tu URL de Supabase";
const char* SUPABASE_PUBLISHABLE_KEY = "tu clave publishable de Supabase";
const char* DISPOSITIVO_TOKEN = "tu token de dispositivo";

const char* TELEGRAM_TOKEN   = "tu token de Telegram";
const char* TELEGRAM_CHAT_ID = "tu chat ID de Telegram";

const int HORA_AVISO = 9;   // aviso diario a las 09:00
const int MIN_AVISO  = 0;
const bool PRUEBA_AL_ARRANCAR = true;  // true = manda un aviso apenas arranca (ponelo en false después de probar)

Preferences prefs;
unsigned long ultimoIntento = 0;

void conectarWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.mode(WIFI_STA);
  WiFi.setTxPower(WIFI_POWER_8_5dBm);
  WiFi.begin(WIFI_SSID, WIFI_CLAVE);
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 20000) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();
}

bool obtenerResumen(JsonDocument& doc) {
  WiFiClientSecure cliente;
  cliente.setInsecure();
  HTTPClient http;
  String url = String(SUPABASE_URL) + "/rest/v1/rpc/resumen_esp32";
  if (!http.begin(cliente, url)) return false;
  http.addHeader("apikey", SUPABASE_PUBLISHABLE_KEY);
  http.addHeader("Content-Type", "application/json");
  String cuerpo = String("{\"p_token\":\"") + DISPOSITIVO_TOKEN + "\"}";
  int codigo = http.POST(cuerpo);
  Serial.printf("Supabase: %d\n", codigo);
  bool ok = false;
  if (codigo == 200) {
    ok = !deserializeJson(doc, http.getString());
  }
  http.end();
  return ok;
}

bool enviarTelegram(const String& texto) {
  WiFiClientSecure cliente;
  cliente.setInsecure();
  HTTPClient http;
  String url = String("https://api.telegram.org/bot") + TELEGRAM_TOKEN + "/sendMessage";
  if (!http.begin(cliente, url)) return false;
  http.addHeader("Content-Type", "application/json");
  JsonDocument doc;
  doc["chat_id"] = TELEGRAM_CHAT_ID;
  doc["text"] = texto;
  String cuerpo;
  serializeJson(doc, cuerpo);
  int codigo = http.POST(cuerpo);
  Serial.printf("Telegram: %d\n", codigo);
  http.end();
  return codigo == 200;
}

// El texto del mensaje lo arma Supabase (función resumen_esp32), así se puede cambiar sin volver a subir el sketch.
// true si todo salió bien (o si no había nada para avisar)
bool avisar() {
  JsonDocument doc;
  if (!obtenerResumen(doc)) return false;
 int cantidad = doc["cantidad"];
  if (cantidad == 0) {
    Serial.println("Nada para avisar hoy");
    return true;
  }
  const char* mensaje = doc["mensaje"] | "";
  if (strlen(mensaje) == 0) return false;
  return enviarTelegram(String(mensaje));
}

void setup() {
  Serial.begin(115200);
  delay(3000);
  prefs.begin("cobros", false);
  Serial.println("Arrancando...");
  conectarWifi();
  Serial.print("IP: ");
  Serial.println(WiFi.localIP());
  configTime(-3 * 3600, 0, "pool.ntp.org", "time.google.com");  // hora de Argentina
  if (PRUEBA_AL_ARRANCAR && WiFi.status() == WL_CONNECTED) {
    avisar();
  }
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) conectarWifi();

  struct tm t;
  if (WiFi.status() == WL_CONNECTED && getLocalTime(&t, 2000)) {
    int hoyNum = (t.tm_year + 1900) * 10000 + (t.tm_mon + 1) * 100 + t.tm_mday;
    bool esHora = t.tm_hour > HORA_AVISO || (t.tm_hour == HORA_AVISO && t.tm_min >= MIN_AVISO);
    bool yaEnviado = prefs.getInt("ultimo", 0) == hoyNum;
    bool puedeReintentar = ultimoIntento == 0 || millis() - ultimoIntento > 5UL * 60UL * 1000UL;
    if (esHora && !yaEnviado && puedeReintentar) {
      ultimoIntento = millis();
      if (avisar()) prefs.putInt("ultimo", hoyNum);
    }
  }
  delay(10000);
}
