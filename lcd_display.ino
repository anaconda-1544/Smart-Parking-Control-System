#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// Change 0x3F to 0x27 if your I2C scanner finds that address.
LiquidCrystal_I2C lcd(0x3F, 16, 2);

void showLines(String top, String bottom) {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print(top.substring(0, 16));
  lcd.setCursor(0, 1);
  lcd.print(bottom.substring(0, 16));
}

void setup() {
  Serial.begin(9600);
  lcd.init();
  lcd.backlight();
  showLines("NODE2 READY", "WAITING...");
}

void loop() {
  if (Serial.available()) {
    String line = Serial.readStringUntil('\n');
    line.trim();
    int separator = line.indexOf('|');
    if (separator >= 0) {
      showLines(line.substring(0, separator), line.substring(separator + 1));
    }
  }
}
