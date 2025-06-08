from flask import Flask, render_template, jsonify, request, redirect, url_for
import serial
import threading
import time
import glob
import sys
import os
import datetime # For date/time operations
import traceback # For printing error details
import json # For JSON handling

# --- AI Integration ---
from openai import OpenAI # OpenAI API client

# Initialize OpenAI client with API key from environment variable
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))

app = Flask(__name__)

# --- Arduino Serial Port Configuration ---
def find_arduino_port():
    print("Searching for Arduino serial port...")
    ports = []
    # List possible serial ports based on OS
    if sys.platform.startswith('win'):
        ports = ['COM%s' % (i + 1) for i in range(256)]
    elif sys.platform.startswith('linux') or sys.platform.startswith('cygwin'):
        ports = glob.glob('/dev/ttyACM*') + glob.glob('/dev/ttyUSB*')
    elif sys.platform.startswith('darwin'):
        ports = glob.glob('/dev/tty.usbmodem*') + glob.glob('/dev/tty.usbserial*')
    
    found_ports = []
    for port in ports:
        try:
            s = serial.Serial(port, baudrate=9600, timeout=0.1)
            s.close()
            # Filter for common Arduino port identifiers
            if any(id_str in port for id_str in ['usbmodem', 'ttyACM', 'ttyUSB', 'COM']):
                 found_ports.append(port)
        except (OSError, serial.SerialException):
            pass
    
    if found_ports:
        found_ports.sort()
        print(f"✅ Found Arduino ports: {found_ports}")
        return found_ports[0] # Return the first found port
    
    print("❌ No Arduino serial port found.")
    return None

# Attempt to connect to the Arduino
arduino_port = find_arduino_port()
arduino = None
if arduino_port:
    try:
        arduino = serial.Serial(arduino_port, 9600, timeout=1) 
        print(f"✅ Connected to Arduino on {arduino_port}")
        arduino.reset_input_buffer()
        time.sleep(2) # Allow Arduino to reset
    except serial.SerialException as e:
        print(f"❌ Failed to connect to Arduino: {e}")
        arduino = None
else:
    print("❌ No Arduino port found on startup.")
    arduino = None

# --- Global Application Data ---
data = {
    "stress": "Loading...",          # Current stress level
    "movement": 0,                   # Movement from accelerometer
    "time_left": "Loading...",       # Time until plan deadline
    "progress": 0,                   # Daily task completion percentage
    "overall_plan_progress": 0,      # Overall plan progress (time-based)
    "mood": "Unknown",               # Mood from Teachable Machine
    "gsr": 0,                        # Raw GSR reading
    "study_plan": None,              # Full text of AI-generated study plan
    "study_plan_structured": None,   # Structured JSON version of AI plan
    "plan_start_date": None,         # Date plan was generated
    "plan_deadline": None            # Deadline from user input
}

# --- Task Management Variables ---
current_day_tasks = []             # List of tasks for the current day
_tasks_are_fresh_for_today = False # Flag to prevent redundant task repopulation on same day

# --- Helper: Generate unique task IDs ---
task_id_counter = 0
def get_next_task_id():
    global task_id_counter
    task_id_counter += 1
    return f"task-{task_id_counter}"

# --- Update daily task progress ---
def update_overall_progress():
    global data, current_day_tasks
    if not current_day_tasks:
        data["progress"] = 0
        return

    completed_count = sum(1 for task in current_day_tasks if task['completed'])
    total_count = len(current_day_tasks)
    data["progress"] = round((completed_count / total_count) * 100)
    print(f"📈 Daily progress updated: {data['progress']}%")

# --- Calculate overall plan progress based on time elapsed ---
def calculate_overall_plan_progress():
    global data
    if not data["plan_start_date"] or not data["plan_deadline"]:
        data["overall_plan_progress"] = 0
        data["time_left"] = "N/A"
        return

    try:
        start_date = datetime.datetime.fromisoformat(data["plan_start_date"]).date()
        deadline_date = datetime.datetime.fromisoformat(data["plan_deadline"]).date()
        current_date = datetime.date.today()

        total_duration = (deadline_date - start_date).days
        elapsed_duration = (current_date - start_date).days

        if total_duration <= 0: # Deadline is today or in the past
            data["overall_plan_progress"] = 100 if elapsed_duration >= 0 else 0
        else:
            progress_percentage = (elapsed_duration / total_duration) * 100
            data["overall_plan_progress"] = max(0, min(100, round(progress_percentage)))
        
        # Calculate remaining time
        time_remaining_delta = deadline_date - current_date
        if time_remaining_delta.days < 0:
            data["time_left"] = "Past Deadline"
        else:
            days = time_remaining_delta.days
            hours = time_remaining_delta.seconds // 3600
            data["time_left"] = f"{days}d {hours}h"

        print(f"📊 Overall plan progress updated: {data['overall_plan_progress']}% ({data['time_left']})")

    except Exception as e:
        print(f"❌ Error calculating overall plan progress: {e}")
        traceback.print_exc()
        data["overall_plan_progress"] = 0
        data["time_left"] = "Error"

# --- Populate daily tasks from AI plan or set defaults ---
def _set_daily_tasks_from_ai_plan_or_defaults():
    global current_day_tasks, _tasks_are_fresh_for_today

    today_str = datetime.date.today().isoformat()
    new_tasks_list = []
    found_tasks_in_plan = False

    # Try to get tasks from the structured AI plan
    if data["study_plan_structured"] and "weekly_tasks" in data["study_plan_structured"]:
        for week_data in data["study_plan_structured"]["weekly_tasks"]:
            if "daily_tasks" in week_data:
                for daily_entry in week_data["daily_tasks"]:
                    if daily_entry.get("date") == today_str:
                        for task_text in daily_entry.get("tasks", []):
                            new_tasks_list.append({'id': get_next_task_id(), 'text': task_text, 'completed': False})
                        found_tasks_in_plan = True
                        break 
            if found_tasks_in_plan:
                break
    
    # Assign tasks or fall back to defaults
    if found_tasks_in_plan:
        current_day_tasks = new_tasks_list
        print(f"✅ Tasks populated from stored AI plan for {today_str}.")
    else:
        print(f"⚠️ No specific tasks found for {today_str} in stored AI plan. Populating default tasks.")
        current_day_tasks = [
            {'id': get_next_task_id(), 'text': 'Default task: Check dashboard updates', 'completed': False},
            {'id': get_next_task_id(), 'text': 'Default task: Review general subject basics', 'completed': False},
            {'id': get_next_task_id(), 'text': 'Default task: Explore optional resources', 'completed': False}
        ]
    
    _tasks_are_fresh_for_today = True # Mark tasks as fresh
    update_overall_progress() # Update daily progress

# --- Main function to populate/refresh tasks ---
def populate_daily_tasks():
    global _tasks_are_fresh_for_today
    today_str = datetime.date.today().isoformat()

    # Re-evaluate tasks if it's a new day or if tasks haven't been set for today yet
    if not _tasks_are_fresh_for_today or (data["plan_start_date"] and datetime.datetime.fromisoformat(data["plan_start_date"]).date().isoformat() != today_str): 
        print("🗓️ Re-evaluating task population for new day or fresh start.")
        _set_daily_tasks_from_ai_plan_or_defaults()
    else:
        print("🗓️ Tasks already fresh for today. Skipping repopulation.")
    
    # Always update progress metrics
    calculate_overall_plan_progress() 
    update_overall_progress() 

# --- Initial task population on app startup ---
_set_daily_tasks_from_ai_plan_or_defaults() 

last_mood_played_tone_for = "Initial" # To prevent repeated happy tones

# --- Break Reminder Logic Variables ---
high_stress_start_time = None
is_break_reminder_active = False
BREAK_REMINDER_DURATION_SECONDS = 300 # 5 minutes

# --- Read data from Arduino serial port ---
def read_serial():
    global arduino, high_stress_start_time, is_break_reminder_active
    print("Starting serial read thread...")
    while True:
        if arduino:
            try:
                line = arduino.readline().decode('utf-8').strip()
                if not line: continue # Skip empty lines

                if line.startswith("GSR:"):
                    parts = line.split(",")
                    
                    gsr_val, ax_val, ay_val, az_val = None, None, None, None

                    for part in parts: # Parse all sensor values
                        if part.startswith("GSR:"): gsr_val = int(part.split(":")[1])
                        elif part.startswith("AX:"): ax_val = float(part.split(":")[1])
                        elif part.startswith("AY:"): ay_val = float(part.split(":")[1])
                        elif part.startswith("AZ:"): az_val = float(part.split(":")[1])
                    
                    if all(v is not None for v in [gsr_val, ax_val, ay_val, az_val]):
                        movement = abs(ax_val) + abs(ay_val) + abs(az_val)

                        # --- Combined Stress Calculation ---
                        current_stress_score = 0 
                        gsr_normalized = gsr_val / 1023.0
                        current_stress_score += gsr_normalized * 70

                        HIGH_MOVEMENT_THRESHOLD = 15.0 
                        if movement > HIGH_MOVEMENT_THRESHOLD:
                            current_stress_score += 15 

                        current_mood = data["mood"] 
                        if current_mood == "Happy":
                            current_stress_score = max(0, current_stress_score - 15) 
                        elif current_mood in ["Sad", "Angry", "Fearful", "Disgusted", "Surprised"]: 
                            current_stress_score = min(100, current_stress_score + 10) 

                        current_stress_score = max(0, min(100, current_stress_score))

                        # Map score to stress level
                        if current_stress_score < 40: display_stress = "Low"
                        elif current_stress_score < 70: display_stress = "Medium"
                        else: display_stress = "High"

                        # --- Break Reminder Logic ---
                        if display_stress == "High": 
                            if high_stress_start_time is None: 
                                high_stress_start_time = time.time()
                                print(f"Stress became HIGH at {time.strftime('%H:%M:%S')}")
                            
                            if not is_break_reminder_active and \
                               (time.time() - high_stress_start_time) >= BREAK_REMINDER_DURATION_SECONDS:
                                
                                if arduino and arduino.is_open:
                                    try:
                                        command = b"VIBRATE_REMINDER\n" # Send vibrate command to Arduino
                                        arduino.write(command)
                                        print(f"📳 Sent command to Arduino: {command.decode().strip()} (Break Reminder)")
                                        is_break_reminder_active = True 
                                    except serial.SerialException as se:
                                        print(f"❌ Error writing to Arduino (vibration reminder): {se}")
                                    except Exception as e:
                                        print(f"❌ General error sending vibration reminder command: {e}")
                        else: # Stress is Low or Medium
                            high_stress_start_time = None
                            is_break_reminder_active = False

                        # Update global data
                        data.update({
                            "gsr": gsr_val,
                            "stress": display_stress, 
                            "movement": round(movement, 2),
                        })
                    else:
                        print(f"⚠️ Incomplete or malformed serial data: {line}")

            except UnicodeDecodeError:
                print(f"⚠️ Failed to decode serial line.")
            except ValueError as ve:
                print(f"⚠️ Data parsing error: {ve} - Line: '{line}'")
            except serial.SerialException as se:
                print(f"❌ Serial communication error: {se}. Reconnecting...")
                arduino = None
                time.sleep(2)
            except Exception as e:
                print(f"⚠️ General serial read/parse error: {e} - Raw Line: '{line}'")
                time.sleep(0.1)
        else: # Arduino not connected
            print("Arduino not connected. Reconnecting attempt...")
            time.sleep(3)
            try:
                re_detected_port = find_arduino_port()
                if re_detected_port:
                    if arduino and arduino.is_open: arduino.close()
                    arduino = serial.Serial(re_detected_port, 9600, timeout=1)
                    print(f"✅ Reconnected to Arduino on {re_detected_port}")
                    arduino.reset_input_buffer()
                    time.sleep(2)
                else:
                    print("Still no Arduino port found.")
            except serial.SerialException as se:
                print(f"❌ Reconnection attempt failed: {se}")
                time.sleep(3)

if arduino:
    threading.Thread(target=read_serial, daemon=True).start()
else:
    print("Warning: Arduino connection not established. Dashboard data will be static.")

# --- AI Study Plan Generation Function ---
def generate_ai_study_plan(subject, goal, time_commitment, deadline, learning_style, current_knowledge):
    """Calls OpenAI GPT to generate a structured study plan in JSON format."""
    
    # Dates for AI prompt
    today_dt_obj = datetime.date.today() 
    deadline_info = ""
    if deadline:
        try:
            deadline_dt_obj = datetime.datetime.fromisoformat(deadline).date()
            deadline_info = f" with a strict deadline on {deadline_dt_obj.isoformat()}"
        except ValueError:
            deadline_info = " (invalid deadline date provided)"
    else:
        deadline_info = " (no specific deadline set, so flexible pacing is preferred)"

    prompt_today_str = today_dt_obj.isoformat()
    prompt_tomorrow_str = (today_dt_obj + datetime.timedelta(days=1)).isoformat()
    prompt_day_after_tomorrow_str = (today_dt_obj + datetime.timedelta(days=2)).isoformat()

    try:
        prompt = f"""
        You are a helpful AI assistant specialized in creating personalized study plans.
        Generate a comprehensive study plan based on the user's input.
        
        Your output MUST be a JSON string with two top-level keys:
        "overall_plan": A detailed, multi-week study plan in markdown format.
        "weekly_tasks": An array of objects, each representing a week.
                        Each week object MUST have: "week", "theme", and "daily_tasks" (array of objects).
                        Each daily_tasks object MUST have: "date" (YYYY-MM-DD) and "tasks" (array of short strings).

        Use current and future dates for "daily_tasks" (first 3 days).
        Ensure "daily_tasks" includes at least 3-5 tasks per day for the first 3 days.

        User Input Details:
        Subject: {subject}
        Goal: {goal}
        Weekly Time Commitment: {time_commitment} hours
        Deadline (if any): {deadline_info}
        Preferred Learning Style: {learning_style}
        Current Knowledge Level (1=Beginner, 5=Expert): {current_knowledge}

        Dates for daily tasks: Today: {prompt_today_str}, Tomorrow: {prompt_tomorrow_str}, Day After Tomorrow: {prompt_day_after_tomorrow_str}
        """
        print(f"Sending prompt to OpenAI for subject: {subject}")

        response = client.chat.completions.create(
            model="gpt-4-turbo-preview", 
            messages=[
                {"role": "system", "content": "You are a helpful study plan generator AI that outputs structured JSON."},
                {"role": "user", "content": prompt}
            ],
            response_format={ "type": "json_object" }, 
            max_tokens=1500, 
            temperature=0.7 
        )
        
        ai_response_content = response.choices[0].message.content
        print("Received response from OpenAI.")
        return ai_response_content

    except Exception as e:
        print(f"Error calling OpenAI API: {e}")
        traceback.print_exc()
        return json.dumps({
            "overall_plan": "Failed to generate study plan due to an AI API error. Check key/internet/logs.",
            "weekly_tasks": [] 
        })

# --- Flask Routes ---

@app.route('/')
def index():
    return render_template('questions.html')

@app.route('/dashboard')
def dashboard():
    populate_daily_tasks() 
    return render_template('dashboard.html')

@app.route('/meditation_break')
def meditation_break():
    return render_template('meditation.html')

@app.route('/data')
def get_data():
    populate_daily_tasks() 
    return jsonify(data)

@app.route("/set_mood", methods=["POST"])
def set_mood():
    global last_mood_played_tone_for
    try:
        mood = request.json.get("mood")
        if mood:
            print(f"🧠 Teachable Machine Mood received: {mood}")
            data["mood"] = mood 

            if arduino and arduino.is_open:
                if mood == "Calm": # Buzzer plays for 'Calm' mood
                    if last_mood_played_tone_for != "Calm": 
                        try:
                            command = b"PLAY_HAPPY_TONE\n"
                            arduino.write(command)
                            print(f"🎵 Sent to Arduino: {command.decode().strip()} (Calm mood tone)") 
                            last_mood_played_tone_for = "Calm" 
                        except serial.SerialException as se:
                            print(f"❌ Arduino write error: {se}")
                        except Exception as e:
                            print(f"❌ General Arduino command error: {e}")
                else: # Reset trigger if mood changes from 'Calm'
                    if last_mood_played_tone_for == "Calm": 
                        print(f"Mood changed from Calm to {mood}. Resetting tone trigger.") 
                    last_mood_played_tone_for = mood
            
            return jsonify({"status": "received", "mood": mood})
        else:
            print("⚠️ No mood provided in /set_mood request.")
            return jsonify({"status": "error", "message": "No mood provided"}), 400
    except Exception as e:
        print(f"Error processing /set_mood: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/generate_plan', methods=['POST'])
def handle_generate_plan():
    global data, current_day_tasks, _tasks_are_fresh_for_today
    try:
        user_inputs = request.get_json()
        subject = user_inputs.get('subject')
        goal = user_inputs.get('goal')
        time_commitment = int(user_inputs.get('timeCommitment', 0))
        deadline = user_inputs.get('deadline') 
        learning_style = user_inputs.get('learningStyle')
        current_knowledge = int(user_inputs.get('currentKnowledge', 3))

        if not all([subject, goal, time_commitment, learning_style]):
            print("⚠️ Missing required fields in /generate_plan.")
            return jsonify({"status": "error", "message": "Missing required fields"}), 400

        data["plan_start_date"] = datetime.date.today().isoformat()
        data["plan_deadline"] = deadline 
        
        generated_plan_raw_json_string = ""
        parsed_ai_output = None

        try:
            print("Attempting AI study plan generation...")
            generated_plan_raw_json_string = generate_ai_study_plan(
                subject, goal, time_commitment, deadline, learning_style, current_knowledge
            )
            print("AI study plan raw output obtained.")
            
            parsed_ai_output = json.loads(generated_plan_raw_json_string)
            data["study_plan_structured"] = parsed_ai_output
            data["study_plan"] = parsed_ai_output.get("overall_plan", "No overall plan provided in structured output.")
            print("AI study plan parsed successfully.")

        except json.JSONDecodeError as json_e:
            print(f"❌ Error decoding AI response JSON: {json_e}")
            traceback.print_exc()
            data["study_plan_structured"] = None
            data["study_plan"] = generated_plan_raw_json_string
            print("AI response was not valid JSON. Storing raw text for overall plan.")
        except Exception as ai_e:
            print(f"❌ AI generation/parsing error: {ai_e}")
            traceback.print_exc()
            data["study_plan_structured"] = None
            data["study_plan"] = generated_plan_raw_json_string if generated_plan_raw_json_string else "Failed to generate AI study plan."
            print("AI study plan generation failed.")
        
        # --- Task population after plan generation ---
        new_tasks_list = []
        today_str = datetime.date.today().isoformat()
        found_tasks_for_today_in_new_plan = False

        if data["study_plan_structured"] and "weekly_tasks" in data["study_plan_structured"]:
            for week_data in data["study_plan_structured"]["weekly_tasks"]:
                if "daily_tasks" in week_data:
                    for daily_entry in week_data["daily_tasks"]:
                        if daily_entry.get("date") == today_str:
                            for task_text in daily_entry.get("tasks", []):
                                new_tasks_list.append({'id': get_next_task_id(), 'text': task_text, 'completed': False})
                            found_tasks_for_today_in_new_plan = True
                            break
                if found_tasks_for_today_in_new_plan:
                    break
        
        if found_tasks_for_today_in_new_plan:
            current_day_tasks = new_tasks_list
            print(f"✅ Tasks for {today_str} set from newly generated AI plan.")
        else:
            current_day_tasks = [
                {'id': get_next_task_id(), 'text': 'Default task: Review newly generated plan', 'completed': False},
                {'id': get_next_task_id(), 'text': 'Default task: Identify first action item from plan', 'completed': False}
            ]
            print("⚠️ New AI plan lacked tasks for today. Populating fallback tasks.")
        
        _tasks_are_fresh_for_today = True 
        update_overall_progress() 
        calculate_overall_plan_progress() 

        print("Sending success response for study plan generation.")
        return jsonify({"status": "success", "message": "Study plan generated and saved."})

    except ValueError as ve:
        print(f"⚠️ Invalid number format: {ve}")
        return jsonify({"status": "error", "message": f"Invalid number format: {str(ve)}"}), 400
    except Exception as e:
        print(f"❌ General server error: {e}")
        traceback.print_exc()
        return jsonify({"status": "error", "message": f"Server error during study plan generation: {str(e)}"}), 500

@app.route('/get_study_plan')
def get_study_plan():
    return jsonify({"plan": data["study_plan"]})

@app.route('/get_daily_tasks')
def get_daily_tasks():
    populate_daily_tasks() 
    return jsonify({"tasks": current_day_tasks})

@app.route('/update_task_status', methods=['POST'])
def update_task_status():
    global current_day_tasks
    task_id = request.json.get('id')
    completed_status = request.json.get('completed')

    if task_id is None or completed_status is None:
        print("⚠️ Missing task ID or completed status.")
        return jsonify({"status": "error", "message": "Missing task ID or completed status"}), 400

    for task in current_day_tasks:
        if task['id'] == task_id:
            task['completed'] = completed_status
            print(f"✅ Task '{task['text']}' status updated to {completed_status}")
            update_overall_progress() 
            calculate_overall_plan_progress() 
            return jsonify({"status": "success", "task": task})
    
    print(f"❌ Task '{task_id}' not found.")
    return jsonify({"status": "error", "message": "Task not found"}), 404

if __name__ == "__main__":
    # Ensure necessary folders exist
    if not os.path.exists('templates'): os.makedirs('templates')
    if not os.path.exists('static'): os.makedirs('static')
    if not os.path.exists('static/model'): os.makedirs('static/model')
    if not os.path.exists('static/audio'): os.makedirs('static/audio')

    app.run(debug=True, port=5000)