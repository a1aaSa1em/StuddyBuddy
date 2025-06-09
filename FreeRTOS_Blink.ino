#include <Wire.h>
#include <Adafruit_Sensor.h>
#include <Adafruit_BNO055.h>
#include <utility/imumaths.h>

const int gsrPin = A0;
const int buzzerPin = 8;
const int motorPin = 10; 
const int unmotivatedButtonPin = 11; 
const int ledPin = LED_BUILTIN;      

// Button state variables
int lastUnmotivatedButtonState = HIGH; 

// Timers for button debouncing
unsigned long lastUnmotivatedDebounceTime = 0;
const long debounceDelay = 50; 

// Timers for serial send and buzzer check
unsigned long previousMillisSerialSend = 0;
const long intervalSerialSend = 1000; 

unsigned long previousMillisBuzzerCheck = 0;
const long intervalBuzzerCheck = 100; 

// Global variables for LED blink patterns (for single LED)
unsigned long _lastLedHeartbeatMillis = 0;
const long _heartbeatInterval = 1000; // Slow blink cycle: 500ms on, 500ms off
bool _isLedOnForHeartbeat = false; // State of the heartbeat blink

unsigned long _lastExclamationLedMillis = 0; 
const long _exclamationInterval = 100; // Rapid blink cycle: 50ms on, 50ms off

const int GSR_NOT_ON_FINGER_THRESHOLD = 50; // Threshold for GSR "not on finger"

Adafruit_BNO055 bno = Adafruit_BNO055(55, 0x28);

// Define notes (frequencies in Hz)
#define NOTE_C5  523
#define NOTE_D5  587
#define NOTE_E5  659
#define NOTE_G5  784
#define NOTE_C6  1047
#define NOTE_C7  2093 

// Happy Tone Melody
int happyMelody[] = {NOTE_E5, NOTE_G5, NOTE_C6}; 
int happyNoteDurations[] = {40, 40, 70}; 
const int happyMelodyLength = sizeof(happyMelody) / sizeof(happyMelody[0]);


// --- Removed RGB Helper functions ---


void setup() {
  Serial.begin(9600); 
  while (!Serial); 
  delay(2000); 

  pinMode(buzzerPin, OUTPUT);
  pinMode(motorPin, OUTPUT); 
  pinMode(unmotivatedButtonPin, INPUT);     
  
  // Reverted: Set single LED pin as output
  pinMode(ledPin, OUTPUT); 

  if (!bno.begin()) {
    while (1) {
      digitalWrite(ledPin, HIGH); delay(500); digitalWrite(ledPin, LOW); delay(500); 
    }
  }
  bno.setExtCrystalUse(true);

  // Brief tone and LED flash to indicate setup is complete (reverted to single LED)
  tone(buzzerPin, 1000, 100);
  delay(150);
  noTone(buzzerPin);
  digitalWrite(ledPin, HIGH); // Flash LED
  delay(300);
  digitalWrite(ledPin, LOW); // Turn off LED
}

void loop() {
  unsigned long currentMillis = millis();

  // --- Send Serial Data to Flask App ---
  if (currentMillis - previousMillisSerialSend >= intervalSerialSend) {
    previousMillisSerialSend = currentMillis;

    int gsrValue = analogRead(gsrPin);
    imu::Vector<3> acc = bno.getVector(Adafruit_BNO055::VECTOR_ACCELEROMETER);

    Serial.print("GSR:");
    Serial.print(gsrValue);
    Serial.print(",AX:"); 
    Serial.print(acc.x(), 2);
    Serial.print(",AY:"); 
    Serial.print(acc.y(), 2);
    Serial.print(",AZ:"); 
    Serial.println(acc.z(), 2);
  }

  // --- Read Commands from Flask App ---
  if (Serial.available()) {
    String command = Serial.readStringUntil('\n');
    command.trim(); 

    if (command.equals("PLAY_HAPPY_TONE")) {
      playHappyTone();
    } 
  }

  // --- Read Unmotivated Button Press and Send to Flask ---
  int readingUnmotivated = digitalRead(unmotivatedButtonPin);
  if (readingUnmotivated != lastUnmotivatedButtonState) {
    lastUnmotivatedDebounceTime = currentMillis;
  }
  if ((currentMillis - lastUnmotivatedDebounceTime) > debounceDelay) {
    if (readingUnmotivated == HIGH) { 
      Serial.println("BUTTON_UNMOTIVATED"); 
    }
  }
  lastUnmotivatedButtonState = readingUnmotivated;


  // --- Buzzer Control Logic (for Stress Tone) & LED Control (for single LED) ---
  if (currentMillis - previousMillisBuzzerCheck >= intervalBuzzerCheck) {
    previousMillisBuzzerCheck = currentMillis; 

    int currentGsr = analogRead(gsrPin);

    // State 1: High Stress (GSR > 550) - LED SOLID ON
    if (currentGsr > 550) { 
      tone(buzzerPin, 800, 100); 
      digitalWrite(ledPin, HIGH); // LED solid ON for high stress
      _isLedOnForHeartbeat = true; // Reset heartbeat state
    } 
    // State 2: GSR Not on Finger (e.g., very low reading, indicates open circuit/not touching) - LED RAPID BLINK ("!")
    else if (currentGsr < GSR_NOT_ON_FINGER_THRESHOLD) { 
      noTone(buzzerPin); 
      if (currentMillis - _lastExclamationLedMillis >= _exclamationInterval / 2) {
          _lastExclamationLedMillis = currentMillis; 
          // Toggle LED for rapid blink
          digitalWrite(ledPin, digitalRead(ledPin) == HIGH ? LOW : HIGH); 
      }
      _isLedOnForHeartbeat = false; // Reset heartbeat state
    }
    // State 3: On Finger (Normal/Medium Stress, not high stress or not on finger) - LED SLOW HEARTBEAT BLINK ("❤")
    else { 
      noTone(buzzerPin);
      if (currentMillis - _lastLedHeartbeatMillis >= _heartbeatInterval / 2) {
          _lastLedHeartbeatMillis = currentMillis;
          _isLedOnForHeartbeat = !_isLedOnForHeartbeat; 
          digitalWrite(ledPin, _isLedOnForHeartbeat ? HIGH : LOW); // Toggle LED for heartbeat
      }
    }
  }

  delay(1); 
}

// Function to play the happy tone melody
void playHappyTone() {
  for (int i = 0; i < happyMelodyLength; i++) {
    tone(buzzerPin, happyMelody[i]);     
    delay(happyNoteDurations[i]);         
    noTone(buzzerPin);                    
  }
}

// Function to vibrate the motor (kept for completeness, but its use is removed above)
void vibrateMotor(int duration_ms) {
  digitalWrite(motorPin, HIGH);
  delay(duration_ms);
  digitalWrite(motorPin, LOW);
}