````markdown
#  Study Companion Dashboard – Quick Test Guide

Welcome! This guide will help you quickly set up, run, and test the **Study Companion Dashboard**, a smart AI-powered study planner that adapts to biometric and mood feedback.

---

## How to Run It

### 1. Open Terminal / Command Prompt

Navigate to the project directory (where `app.py` is located):

```bash
cd /path/to/your/study_buddy_dashboard
````

### 2. Activate the Python Virtual Environment

* **macOS/Linux:**

  ```bash
  source venv/bin/activate
  ```

* **Windows (CMD):**

  ```cmd
  venv\Scripts\activate.bat
  ```

* **Windows (PowerShell):**

  ```powershell
  .\venv\Scripts\Activate.ps1
  ```

### 3. Set Your OpenAI API Key

Replace `YOUR_OPENAI_API_KEY_HERE` with your actual API key.(my key will be in the document incase of testing since it shouldnt be public)

* **macOS/Linux:**

  ```bash
  export OPENAI_API_KEY='YOUR_OPENAI_API_KEY_HERE'
  ```

* **Windows (CMD):**

  ```cmd
  set OPENAI_API_KEY=YOUR_OPENAI_API_KEY_HERE
  ```

* **Windows (PowerShell):**

  ```powershell
  $env:OPENAI_API_KEY="YOUR_OPENAI_API_KEY_HERE"
  ```

>  You'll need a valid OpenAI API key (provided separately in the document).

### 4. Run the Flask Server

```bash
flask run
```

Open your browser and visit:

 [http://127.0.0.1:5000/](http://127.0.0.1:5000/)

---

## What to Test

###  Study Plan Generation

* On the first screen, fill in:

  * Subject
  * Goal
  * Weekly Time Commitment
  * Deadline
  * Learning Style
  * Knowledge Level (slider)

* Click **"Generate My Study Plan"**

#### Expected:

You’ll be redirected to the dashboard, and your AI-generated plan will appear in the top section.

---

### Daily Tasks Checklist

* Locate **"Today's Tasks"**
* Check off tasks as you complete them.

#### Expected:

* The **"Daily Task Progress"** wheel updates live.

---

###  Overall Plan Progress

* Check the **"Overall Plan Progress"** section.

#### Expected:

* Reflects the percentage of days passed since the plan started.

---

###  Sensor Readings (GSR, Movement)

* Watch **"GSR Reading"** and **"Movement"** cards.

#### Expected:

* Updates every \~2 seconds (if Arduino is connected).

---

###  Mood Detector (Webcam)

* Allow webcam access when prompted.

#### Expected:

* Your face appears.
* A mood label (e.g., Calm, Stressed) is shown.

---

###  Arduino Feedback *(if connected)*

* GSR Sensor:

  * **No finger** → LED blinks rapidly **(Red)**
  * **On finger** → LED pulses **(Green)**
  * **High GSR** → Buzzer emits **stress tone**
* Calm Mood Detected → Arduino plays **happy tone**

---

###  Calming Meditation Break

* Click **"Take a Calming Break"**

#### Expected:

* A meditation screen opens.
* Click **"Play Meditation"** to begin.
* Timer counts down from 5:00.
* Click **"Skip Break"** or wait for auto-return to dashboard.

---


