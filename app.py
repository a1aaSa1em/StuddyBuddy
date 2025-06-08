from flask import Flask, render_template, jsonify, request, redirect, url_for
import serial
import threading
import time
import glob
import sys
import os
import datetime # For managing dates for tasks
import traceback # To print full stack trace for debugging
import json # For handling JSON parsing

# --- AI Integration ---
from openai import OpenAI # Import the OpenAI client

# Initialize OpenAI Client using the environment variable
# Make sure you've set the OPENAI_API_KEY environment variable!
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))

app = Flask(__name__)

# --- Serial Port Configuration ---
def find_arduino_port():
    print("Searching for Arduino serial port...")
    ports = []
    if sys.platform.startswith('win'):
        ports = ['COM%s' % (i + 1) for i in range(256)]
    elif sys.platform.startswith('linux') or sys.platform.startswith('cygwin'):
        ports = glob.glob('/dev/ttyACM*') + glob.glob('/dev/ttyUSB*')
    elif sys.platform.startswith('darwin'):
        ports = glob.glob('/dev/tty.usbmodem*') + glob.glob('/dev/tty.usbserial*')
    else:
        print("Error: Unsupported platform for serial port auto-detection.")
        return None

    found_ports = []
    for port in ports:
        try:
            s = serial.Serial(port, baudrate=9600, timeout=0.1)
            s.close()
            if any(id_str in port for id_str in ['usbmodem', 'ttyACM', 'ttyUSB', 'COM']):
                 found_ports.append(port)
        except (OSError, serial.SerialException):
            pass
    
    if found_ports:
        found_ports.sort()
        print(f"✅ Found potential Arduino ports: {found_ports}")
        return found_ports[0]
    
    print("❌ No Arduino serial port found.")
    return None

# Attempt to find and connect to the Arduino
arduino_port = find_arduino_port()

arduino = None
if arduino_port:
    try:
        arduino = serial.Serial(arduino_port, 9600, timeout=1) 
        print(f"✅ Successfully connected to Arduino on {arduino_port}")
        arduino.reset_input_buffer()
        time.sleep(2)
    except serial.SerialException as e:
        print(f"❌ Failed to connect to Arduino on {arduino_port}. Error: {e}")
        arduino = None
else:
    print("❌ No Arduino serial port found on startup. Check connection.")
    arduino = None

# --- Global Data Storage ---
data = {
    "stress": "Loading...",
    "movement": 0,
    "time_left": "Loading...", # Will be calculated from deadline
    "progress": 0, # Daily Task Progress
    "overall_plan_progress": 0, # Overall Plan Progress
    "mood": "Unknown",
    "gsr": 0,
    "study_plan": None, 
    "study_plan_structured": None,
    "plan_start_date": None,
    "plan_deadline": None
}

# --- Task Management Variables ---
current_day_tasks = []
_tasks_are_fresh_for_today = False 


# --- Helper to generate unique task IDs (basic) ---
task_id_counter = 0
def get_next_task_id():
    global task_id_counter
    task_id_counter += 1
    return f"task-{task_id_counter}"

# --- Function to update overall progress (for Daily Tasks) ---
def update_overall_progress():
    global data, current_day_tasks
    if not current_day_tasks:
        data["progress"] = 0
        return

    completed_count = sum(1 for task in current_day_tasks if task['completed'])
    total_count = len(current_day_tasks)
    data["progress"] = round((completed_count / total_count) * 100)
    print(f"📈 Daily progress updated: {data['progress']}%")


# --- Function to calculate overall plan progress based on time ---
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

        if total_duration <= 0: # Deadline is today or in the past, or invalid range
            data["overall_plan_progress"] = 100 if elapsed_duration >= 0 else 0
        else:
            progress_percentage = (elapsed_duration / total_duration) * 100
            data["overall_plan_progress"] = max(0, min(100, round(progress_percentage)))
        
        # Calculate time left
        time_remaining_delta = deadline_date - current_date
        if time_remaining_delta.days < 0:
            data["time_left"] = "Past Deadline"
        else:
            days = time_remaining_delta.days
            hours = time_remaining_delta.seconds // 3600 # Convert seconds to hours
            data["time_left"] = f"{days}d {hours}h"

        print(f"📊 Overall plan progress updated: {data['overall_plan_progress']}% ({data['time_left']})")

    except Exception as e:
        print(f"❌ Error calculating overall plan progress: {e}")
        traceback.print_exc()
        data["overall_plan_progress"] = 0
        data["time_left"] = "Error"


# --- Function to populate tasks based on current date and stored AI plan ---
def _set_daily_tasks_from_ai_plan_or_defaults():
    global current_day_tasks, _tasks_are_fresh_for_today

    today_str = datetime.date.today().isoformat()
    
    new_tasks_list = []
    found_tasks_in_plan = False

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
    
    _tasks_are_fresh_for_today = True # Mark tasks as fresh for the current day
    update_overall_progress() # Update daily progress after tasks are set


# --- This function will now be called to refresh tasks IF needed ---
def populate_daily_tasks():
    global _tasks_are_fresh_for_today
    
    # Check if a new day has started since _tasks_are_fresh_for_today was set.
    # We use a flag to prevent unnecessary re-population within the same day.
    # Note: For robust multi-day handling, you might want to store 'last_task_population_date'
    # in a persistent way (e.g., file or database) rather than just a global in-memory var.
    today_str = datetime.date.today().isoformat()
    if not _tasks_are_fresh_for_today or (data["plan_start_date"] and datetime.datetime.fromisoformat(data["plan_start_date"]).date().isoformat() != today_str): # Re-evaluate if it's a new day or plan started
        print("🗓️ Tasks not fresh for today or plan started on a new day. Re-evaluating task population.")
        _set_daily_tasks_from_ai_plan_or_defaults()
    else:
        # This will be common when dashboard is refreshed multiple times on same day
        print("🗓️ Tasks already fresh for today. Skipping re-population logic.")
    
    # Always ensure overall plan progress is calculated and daily progress is updated
    calculate_overall_plan_progress() 
    update_overall_progress() 


# --- Initial task population on startup ---
_set_daily_tasks_from_ai_plan_or_defaults() 

last_mood_played_tone_for = "Initial"

# --- Variables for Break Reminder Logic ---
high_stress_start_time = None
is_break_reminder_active = False
BREAK_REMINDER_DURATION_SECONDS = 300 # 5 minutes of continuous high stress to trigger reminder

# Function to continuously read data from the Arduino serial port
def read_serial():
    global arduino, high_stress_start_time, is_break_reminder_active
    print("Starting serial read thread...")
    while True:
        if arduino:
            try:
                line = arduino.readline().decode('utf-8').strip()
                
                if not line:
                    time.sleep(0.05)
                    continue

                if line.startswith("GSR:"):
                    parts = line.split(",")
                    
                    gsr_val = None
                    ax_val = None
                    ay_val = None
                    az_val = None

                    for part in parts:
                        if part.startswith("GSR:"):
                            try:
                                gsr_val = int(part.split(":")[1])
                            except (IndexError, ValueError):
                                print(f"⚠️ Failed to parse GSR value from '{part}'")
                        elif part.startswith("AX:"):
                            try:
                                ax_val = float(part.split(":")[1])
                            except (IndexError, ValueError):
                                print(f"⚠️ Failed to parse AX value from '{part}'")
                        elif part.startswith("AY:"):
                            try:
                                ay_val = float(part.split(":")[1])
                            except (IndexError, ValueError):
                                print(f"⚠️ Failed to parse AY value from '{part}')")
                        elif part.startswith("AZ:"):
                            try:
                                az_val = float(part.split(":")[1])
                            except (IndexError, ValueError):
                                print(f"⚠️ Failed to parse AZ value from '{part}')")
                    
                    if gsr_val is not None and ax_val is not None and \
                       ay_val is not None and az_val is not None:
                        
                        movement = abs(ax_val) + abs(ay_val) + abs(az_val)

                        # --- NEW: Combined Stress Calculation ---
                        current_stress_score = 0 # Initialize stress score (0-100)

                        # 1. GSR Contribution (up to 70 points)
                        # Assume GSR 0-1023. Map 0-1023 to 0-70.
                        # Higher GSR -> higher score
                        gsr_normalized = gsr_val / 1023.0
                        current_stress_score += gsr_normalized * 70

                        # 2. Movement (Accelerometer) Contribution (up to 15 points)
                        # Adjust these thresholds based on your observed movement data
                        HIGH_MOVEMENT_THRESHOLD = 15.0 # Example: if sum of abs(accel) is high
                        if movement > HIGH_MOVEMENT_THRESHOLD:
                            current_stress_score += 15 # Add points for restlessness

                        # 3. Teachable Machine Mood Contribution (adjusts +/- 15 points)
                        # Get the current mood from the global 'data' dictionary
                        current_mood = data["mood"] 
                        if current_mood == "Happy":
                            current_stress_score = max(0, current_stress_score - 15) # Reduce for happiness
                        elif current_mood in ["Sad", "Angry", "Fearful", "Disgusted", "Surprised"]: # Add other negative moods if your TM model has them
                            current_stress_score = min(100, current_stress_score + 10) # Increase for negative mood

                        # Clamp the final stress score between 0 and 100
                        current_stress_score = max(0, min(100, current_stress_score))

                        # Map the numerical stress score to "Low", "Medium", "High"
                        if current_stress_score < 40:
                            display_stress = "Low"
                        elif current_stress_score < 70:
                            display_stress = "Medium"
                        else: # current_stress_score >= 70
                            display_stress = "High"

                        # Update the global data dictionary
                        data.update({
                            "gsr": gsr_val,
                            "stress": display_stress, # Now uses the combined stress level
                            "movement": round(movement, 2),
                        })
                    else:
                        print(f"⚠️ Incomplete or malformed serial data received: {line}")

            except UnicodeDecodeError:
                print(f"⚠️ Failed to decode serial line. Non-UTF-8 characters or partial line.")
            except ValueError as ve:
                print(f"⚠️ Data parsing error (ValueError): {ve} - Line: '{line}'")
            except serial.SerialException as se:
                print(f"❌ Serial communication error: {se}. Attempting to reconnect...")
                arduino = None
                time.sleep(2)
            except Exception as e:
                print(f"⚠️ General serial read/parse error: {e} - Raw Line: '{line}'")
                time.sleep(0.1)
        else:
            print("Arduino not connected. Attempting to find and reconnect...")
            time.sleep(3)
            try:
                re_detected_port = find_arduino_port()
                if re_detected_port:
                    if arduino and arduino.is_open:
                        arduino.close()
                    arduino = serial.Serial(re_detected_port, 9600, timeout=1)
                    print(f"✅ Reconnected to Arduino on {re_detected_port}")
                    arduino.reset_input_buffer()
                    time.sleep(2)
                else:
                    print("Still no Arduino port found. Will try again.")
            except serial.SerialException as se:
                print(f"❌ Reconnection attempt failed: {se}")
                time.sleep(3)

if arduino:
    threading.Thread(target=read_serial, daemon=True).start()
else:
    print("Warning: Arduino connection not established. Dashboard data will be static.")

# --- AI Study Plan Generation Function ---
def generate_ai_study_plan(subject, goal, time_commitment, deadline, learning_style, current_knowledge):
    """
    This function calls the OpenAI GPT model to generate a structured study plan.
    It expects the AI to output a JSON string in the specified format.
    """
    
    # CRITICAL: For 'Today's Tasks' to work, you MUST instruct your AI to output a JSON string
    # in the following format. The 'overall_plan' will be displayed as text, and 'weekly_tasks'
    # will be parsed for checklists.
    # Ensure the 'response_format={ "type": "json_object" }' is included in the API call.

    # Calculate dates for the prompt, so the AI knows what dates to use for tasks
    # Using datetime.date.today() to represent the start of the plan generation.
    today_dt_obj = datetime.date.today() 
    
    # Make sure to handle if deadline is empty string (from frontend input type="date")
    # If no deadline, we can tell the AI it's "flexible" or "ongoing"
    deadline_info = ""
    if deadline:
        try:
            deadline_dt_obj = datetime.datetime.fromisoformat(deadline).date()
            deadline_info = f" with a strict deadline on {deadline_dt_obj.isoformat()}"
        except ValueError:
            deadline_info = " (invalid deadline date provided)"
    else:
        deadline_info = " (no specific deadline set, so flexible pacing is preferred)"


    # Prepare dates for the AI prompt based on current date
    # Format them for the AI to use in its JSON output
    prompt_today_str = today_dt_obj.isoformat()
    prompt_tomorrow_str = (today_dt_obj + datetime.timedelta(days=1)).isoformat()
    prompt_day_after_tomorrow_str = (today_dt_obj + datetime.timedelta(days=2)).isoformat()
    # Add more days if you want the AI to plan further ahead
    # prompt_day4_str = (today_dt_obj + datetime.timedelta(days=3)).isoformat()


    try:
        # Construct the detailed prompt for the AI
        # This prompt is crucial for getting the AI to output the desired JSON structure.
        prompt = f"""
        You are a helpful AI assistant specialized in creating personalized study plans.
        Generate a comprehensive study plan based on the user's input.
        
        Your output MUST be a JSON string with two top-level keys:
        "overall_plan": A detailed, multi-week study plan in markdown format, covering topics, activities, and resources. This should be a long string, 3-5 paragraphs.
        "weekly_tasks": An array of objects, where each object represents a week. Each week object
                        should have the following keys:
                        - "week" (integer, e.g., 1)
                        - "theme" (string, e.g., "Foundations")
                        - "daily_tasks" (an array of objects, where each object represents a day's tasks)
                        Each daily_tasks object MUST have the following keys:
                        - "date" (string in ISO 8601 YYYY-MM-DD format, representing the specific date for the tasks)
                        - "tasks" (an array of short, actionable strings, each representing a single task)

        Use the provided current date and future dates for "daily_tasks" to make it realistic.
        Ensure "daily_tasks" includes at least 3-5 tasks per day for the first 3 days, using the exact dates provided.

        User Input Details:
        Subject: {subject}
        Goal: {goal}
        Weekly Time Commitment: {time_commitment} hours (distribute this across the week)
        Deadline (if any): {deadline_info}
        Preferred Learning Style: {learning_style}
        Current Knowledge Level (1=Beginner, 5=Expert): {current_knowledge}

        Dates to use for daily tasks (for the first few days of the plan):
        - Today: {prompt_today_str}
        - Tomorrow: {prompt_tomorrow_str}
        - Day After Tomorrow: {prompt_day_after_tomorrow_str}
        
        Example of desired "daily_tasks" format for a week:
        "daily_tasks": [
            {{"date": "{prompt_today_str}", "tasks": ["Task A for today", "Task B for today", "Task C for today"]}},
            {{"date": "{prompt_tomorrow_str}", "tasks": ["Task D for tomorrow", "Task E for tomorrow"]}},
            {{"date": "{prompt_day_after_tomorrow_str}", "tasks": ["Task F for day after tomorrow"]}}
        ]
        """
        print(f"Sending prompt to OpenAI for subject: {subject}")

        # Make the API call to OpenAI
        response = client.chat.completions.create(
            model="gpt-4-turbo-preview", # You can try "gpt-4o" if you have access, or "gpt-3.5-turbo"
            messages=[
                {"role": "system", "content": "You are a helpful study plan generator AI that outputs structured JSON. Be precise with dates and task lists."},
                {"role": "user", "content": prompt}
            ],
            response_format={ "type": "json_object" }, # This tells GPT to return JSON
            max_tokens=1500, # Adjust token limit as needed for plan length
            temperature=0.7 # Controls creativity. 0.7 is balanced.
        )
        
        # Extract the content from the AI's response
        ai_response_content = response.choices[0].message.content
        print("Received response from OpenAI.")
        return ai_response_content

    except Exception as e:
        print(f"Error calling OpenAI API: {e}")
        traceback.print_exc() # Print full traceback for debugging in your terminal
        # Return a valid JSON string that indicates an error, so the frontend doesn't crash
        return json.dumps({
            "overall_plan": "Failed to generate study plan due to an AI API error. Please check your API key, internet connection, or server logs for details.",
            "weekly_tasks": [] # Empty tasks list, ensuring valid JSON structure
        })


# --- Flask Routes ---

@app.route('/')
def index():
    return render_template('questions.html')

@app.route('/dashboard')
def dashboard():
    populate_daily_tasks() # Ensure tasks are populated when dashboard is loaded
    return render_template('dashboard.html')

@app.route('/meditation_break')
def meditation_break():
    return render_template('meditation.html')

@app.route('/data')
def get_data():
    populate_daily_tasks() # Ensure tasks are current before sending dashboard data
    return jsonify(data)

@app.route("/set_mood", methods=["POST"])
def set_mood():
    global last_mood_played_tone_for

    try:
        mood = request.json.get("mood")
        if mood:
            print(f"🧠 Teachable Machine Mood received: {mood}")
            data["mood"] = mood # Update global mood data immediately for stress calculation

            # Logic for Happy Tone (now triggered by 'Calm' mood)
            if arduino and arduino.is_open:
                if mood == "Calm": # Changed from "Happy" to "Calm"
                    if last_mood_played_tone_for != "Calm": # Changed from "Happy" to "Calm"
                        try:
                            command = b"PLAY_HAPPY_TONE\n"
                            arduino.write(command)
                            print(f"🎵 Sent command to Arduino: {command.decode().strip()} (Transitioned to Calm mood tone)") # Updated print statement
                            last_mood_played_tone_for = "Calm" # Changed from "Happy" to "Calm"
                        except serial.SerialException as se:
                            print(f"❌ Error writing to Arduino (mood tone): {se}")
                        except Exception as e:
                            print(f"❌ General error sending mood tone command: {e}")
                else:
                    if last_mood_played_tone_for == "Calm": # Changed from "Happy" to "Calm"
                        print(f"Mood changed from Calm to {mood}. Resetting Calm tone trigger.") # Updated print statement
                    last_mood_played_tone_for = mood
            
            return jsonify({"status": "received", "mood": mood})
        else:
            print("⚠️ Received /set_mood request without 'mood' in JSON body.")
            return jsonify({"status": "error", "message": "No mood provided"}), 400
    except Exception as e:
        print(f"Error processing /set_mood request: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/generate_plan', methods=['POST'])
def handle_generate_plan():
    global data, current_day_tasks, _tasks_are_fresh_for_today
    try:
        user_inputs = request.get_json()
        subject = user_inputs.get('subject')
        goal = user_inputs.get('goal')
        time_commitment = int(user_inputs.get('timeCommitment', 0))
        deadline = user_inputs.get('deadline') # Get deadline string from frontend
        learning_style = user_inputs.get('learningStyle')
        current_knowledge = int(user_inputs.get('currentKnowledge', 3))

        if not all([subject, goal, time_commitment, learning_style]):
            print("⚠️ Missing required fields in /generate_plan request.")
            return jsonify({"status": "error", "message": "Missing required fields"}), 400

        # Store plan start date and deadline
        data["plan_start_date"] = datetime.date.today().isoformat()
        data["plan_deadline"] = deadline # Store the string as received
        
        generated_plan_raw_json_string = ""
        parsed_ai_output = None

        try:
            print("Attempting to generate AI study plan...")
            generated_plan_raw_json_string = generate_ai_study_plan(
                subject, goal, time_commitment, deadline, learning_style, current_knowledge
            )
            print("AI study plan generated raw output.")
            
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
            print(f"❌ Error during AI study plan generation or initial parsing: {ai_e}")
            traceback.print_exc()
            data["study_plan_structured"] = None
            data["study_plan"] = generated_plan_raw_json_string if generated_plan_raw_json_string else "Failed to generate AI study plan due to an internal error."
            print("AI study plan generation failed, or unexpected error occurred.")
        
        # --- LOGIC FOR TASKS AFTER PLAN GENERATION ---
        # Directly populate tasks from the new plan here, overriding previous state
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
            print(f"✅ Tasks for {today_str} set directly from newly generated AI plan.")
        else:
            # If new plan didn't have tasks for today, fallback to default tasks
            current_day_tasks = [
                {'id': get_next_task_id(), 'text': 'Default task: Review newly generated plan', 'completed': False},
                {'id': get_next_task_id(), 'text': 'Default task: Identify first action item from plan', 'completed': False}
            ]
            print("⚠️ Newly generated AI plan did not have tasks for today. Populating fallback tasks.")
        
        _tasks_are_fresh_for_today = True # Mark tasks as fresh for the current day after generation
        update_overall_progress() # Update daily progress based on the newly set tasks
        calculate_overall_plan_progress() # Recalculate overall progress with new start/deadline

        print("Sending success response for study plan generation.")
        return jsonify({"status": "success", "message": "Study plan generated and saved."})

    except ValueError as ve:
        print(f"⚠️ ValueError in /generate_plan: {ve}")
        return jsonify({"status": "error", "message": f"Invalid number format: {str(ve)}"}), 400
    except Exception as e:
        print(f"❌ General error in /generate_plan: {e}")
        traceback.print_exc()
        return jsonify({"status": "error", "message": f"Server error during study plan generation: {str(e)}"}), 500

@app.route('/get_study_plan')
def get_study_plan():
    return jsonify({"plan": data["study_plan"]})

@app.route('/get_daily_tasks')
def get_daily_tasks():
    populate_daily_tasks() # Ensure tasks are current before sending
    return jsonify({"tasks": current_day_tasks})

@app.route('/update_task_status', methods=['POST'])
def update_task_status():
    global current_day_tasks
    task_id = request.json.get('id')
    completed_status = request.json.get('completed')

    if task_id is None or completed_status is None:
        print("⚠️ Missing task ID or completed status in /update_task_status request.")
        return jsonify({"status": "error", "message": "Missing task ID or completed status"}), 400

    for task in current_day_tasks:
        if task['id'] == task_id:
            task['completed'] = completed_status
            print(f"✅ Task '{task['text']}' status updated to {completed_status}")
            update_overall_progress() # Update daily progress
            calculate_overall_plan_progress() # Update overall progress
            return jsonify({"status": "success", "task": task})
    
    print(f"❌ Task with ID '{task_id}' not found for update.")
    return jsonify({"status": "error", "message": "Task not found"}), 404


if __name__ == "__main__":
    if not os.path.exists('templates'):
        os.makedirs('templates')
    if not os.path.exists('static'):
        os.makedirs('static')
    if not os.path.exists('static/model'):
        os.makedirs('static/model')
    if not os.path.exists('static/audio'):
        os.makedirs('static/audio')

    app.run(debug=True, port=5000)