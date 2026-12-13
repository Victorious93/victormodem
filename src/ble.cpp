// BLE GATT: service with RX (write) and TX (notify) characteristics, JSON lines.
// The link must be paired with LE Secure Connections and the provisioned 6-digit passkey (ble_pin) before
// RX can be written or TX notifications enabled, so the api_token never crosses an unencrypted link.
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLESecurity.h>
#include <BLE2902.h>
#include "services.h"
#include "fleet_config.h"

#define SVC_UUID "7a1c0001-5e5f-4d1b-9c3a-56c7f0a0b001"
#define RX_UUID  "7a1c0002-5e5f-4d1b-9c3a-56c7f0a0b001"
#define TX_UUID  "7a1c0003-5e5f-4d1b-9c3a-56c7f0a0b001"
static const esp_gatt_perm_t PAIRED_READ  = ESP_GATT_PERM_READ_ENC_MITM;
static const esp_gatt_perm_t PAIRED_WRITE = ESP_GATT_PERM_WRITE_ENC_MITM;
static BLECharacteristic* tx = nullptr;
static bool connected = false;

class SrvCb : public BLEServerCallbacks {
  void onConnect(BLEServer*) override { connected = true; }
  void onDisconnect(BLEServer* s) override { connected = false; s->getAdvertising()->start(); }
};
class RxCb : public BLECharacteristicCallbacks {
  void onWrite(BLECharacteristic* c) override {
    String v = c->getValue().c_str();
    api_handle(v, [](const String& resp){ ble_notify(resp); });
  }
};
void ble_begin() {
  // No BLE until the box has a token and a pairing passkey: the compiled-in defaults are public. Takes effect
  // after a reboot, like the Wi-Fi AP.
  if (!cfg_provisioned() || !cfg_ble_pin_set()) {
    Serial.println("BLE off: provision api_token and ble_pin over USB, then reboot");
    return;
  }
  BLEDevice::init("VictorModem");
  BLEDevice::setMTU(247);
  BLEDevice::setEncryptionLevel(ESP_BLE_SEC_ENCRYPT_MITM);
  BLESecurity* sec = new BLESecurity();
  sec->setStaticPIN(cfg_ble_pin());                        // display-only device: the phone types the passkey
  sec->setAuthenticationMode(ESP_LE_AUTH_REQ_SC_MITM_BOND);  // LE Secure Connections, MITM-protected, bonded
  uint8_t onlySpecified = ESP_BLE_ONLY_ACCEPT_SPECIFIED_AUTH_ENABLE;
  esp_ble_gap_set_security_param(ESP_BLE_SM_ONLY_ACCEPT_SPECIFIED_SEC_AUTH, &onlySpecified, sizeof(onlySpecified));

  BLEServer* s = BLEDevice::createServer(); s->setCallbacks(new SrvCb());
  BLEService* svc = s->createService(SVC_UUID);
  tx = svc->createCharacteristic(TX_UUID, BLECharacteristic::PROPERTY_NOTIFY);
  tx->setAccessPermissions(PAIRED_READ);
  BLE2902* cccd = new BLE2902();                           // notifications can only be enabled once paired
  cccd->setAccessPermissions(PAIRED_READ | PAIRED_WRITE);
  tx->addDescriptor(cccd);
  BLECharacteristic* rx = svc->createCharacteristic(RX_UUID, BLECharacteristic::PROPERTY_WRITE);
  rx->setAccessPermissions(PAIRED_WRITE);
  rx->setCallbacks(new RxCb());
  svc->start();
  s->getAdvertising()->addServiceUUID(SVC_UUID); s->getAdvertising()->start();
}
void ble_notify(const String& s) {
  if (!connected || !tx) return;
  // chunk to fit MTU; phone reassembles until '\n'
  String m = s + "\n";
  for (size_t i = 0; i < m.length(); i += 180) {
    String part = m.substring(i, i + 180);
    tx->setValue((uint8_t*)part.c_str(), part.length()); tx->notify(); delay(5);
  }
}
