#include <Wire.h>
#include <LiquidCrystal_I2C.h>

LiquidCrystal_I2C lcd(0x3F, 16, 2);

void setup() {
    Serial.begin(9600);
    Serial.setTimeout(100);

    lcd.init();
    lcd.backlight();

    lcd.setCursor(0, 0);
    lcd.print("Parking System");

    lcd.setCursor(0, 1);
    lcd.print("Ready...");
}

void loop() {
    if (Serial.available() > 0) {
        String plate = Serial.readStringUntil('\n');
        plate.trim();

        if (plate.length() > 0) {
            lcd.clear();

            lcd.setCursor(0, 0);
            lcd.print("WELCOME!");

            lcd.setCursor(0, 1);
            lcd.print(plate.substring(0, 16));

            Serial.println("OK");
        }
    }
}