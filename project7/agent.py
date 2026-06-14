import json
import os
import time
import numpy as np
import uiautomation as auto
import speech_recognition as sr
from dotenv import load_dotenv
import google.generativeai as genai
import re

# ==========================================
# PHASE 0: CONFIGURATION & AUTHENTICATION
# ==========================================
#load_dotenv()
#API_KEY = os.environ.get("GEMINI_API_KEY")

API_KEY = ""

if not API_KEY:
    raise ValueError("❌ FATAL: API Key not found. Check your .env file.")

genai.configure(api_key=API_KEY)

# The Planner Model (Requires strict JSON output)
planner_model = genai.GenerativeModel(
    "gemini-2.5-flash",
    generation_config={"response_mime_type": "application/json"}
)

# ==========================================
# PHASE 1: THE EARS (VOICE INPUT)
# ==========================================
def listen_for_command():
    r = sr.Recognizer()
    with sr.Microphone() as source:
        print("\n🟢 Listening... (Say 'exit' to shut down)")
        # Calibrate the mic to ignore laptop fan noise
        r.adjust_for_ambient_noise(source, duration=0.5)
        
        try:
            # Captures your voice. Stops listening automatically when you stop speaking.
            audio = r.listen(source, timeout=5, phrase_time_limit=10)
        except sr.WaitTimeoutError:
            return ""

    print("🧠 Transcribing via Cloud API...")
    
    try:
        # Reverted back to the standard Google Web STT
        text = r.recognize_google(audio)
        
        # Clean up the text
        command = text.strip().lower()
        command = re.sub(r'[^\w\s]', '', command) 
        
        print(f"🗣️ User: '{command}'")
        return command
        
    except sr.UnknownValueError:
        print("❌ Could not understand audio.")
        return ""
    except sr.RequestError as e:
        print(f"❌ Network/API Error: {e}")
        return ""
    except Exception as e:
        print(f"❌ Transcription Error: {e}")
        return ""

# ==========================================
# PHASE 2: BOOT-UP MEMORY (PARALLEL INDEXING)
# ==========================================
def load_matrix_database(json_path):
    """Flattens the JSON but preserves UI Hierarchy as Breadcrumb Paths."""
    print("🧠 Booting up agent memory...")
    
    with open(json_path, 'r', encoding='utf-8') as f:
        master_tree = json.load(f)

    id_list = []
    vector_list = []

    
    # UPGRADE: Added 'current_path' to track the hierarchy
    def extract_nodes(node, current_path=""):
        raw_id = node.get("automation_id") or node.get("AutomationId") or ""
        raw_name = node.get("name") or node.get("Name") or ""
        
        # ---> 1. THE GHOST NODE ERADICATOR <---
        # If the name is "Close" or "Light Dismiss" and it's NOT a standard window control button
        if raw_name in ["Light Dismiss", "Close", "Close Settings"] and "Window" not in (node.get("control_type") or ""):
            # Skip adding this node, BUT keep crawling its children just in case
            for child in node.get("children", []) or node.get("Children", []):
                extract_nodes(child, current_path)
            return 

        # ---> 2. THE REDUNDANT WRAPPER ERADICATOR <---
        # If the node is a useless structural wrapper, SKIP IT, but keep its children!
        if raw_id in ["InternalExpander", "ScrollViewer", "ScrollContentViewer", "ItemsPresenter"]:
            for child in node.get("children", []) or node.get("Children", []):
                # Pass down the current path without adding the useless wrapper's name!
                extract_nodes(child, current_path)
            return
            
        # ---> THE HOLY TRINITY UPGRADE: Grab the Control Type! <---
        raw_type = node.get("control_type") or node.get("ControlTypeName") or node.get("ClassName") or ""
        
        display_name = raw_name if raw_name else raw_id

        # Build the breadcrumb string (e.g., "View -> Headings -> Title")
        if current_path and display_name:
            node_path = f"{current_path} -> {display_name}"
        else:
            node_path = display_name if display_name else current_path

        semantic = node.get("semantic_data") or node.get("SemanticData")
        
        if semantic and (semantic.get("vector") or semantic.get("Vector")):
            raw_vector = semantic.get("vector") or semantic.get("Vector")
            
            # Store the dictionary WITH the structural path AND the new Type attribute
            id_list.append({
                "id": raw_id,
                "name": raw_name,
                "type": raw_type,  # <--- NEW: Crucial for strict UI matching!
                "path": node_path  # <--- NEW: The AI will read this!
            })
            vector_list.append(raw_vector)
            
        # Pass the path down to the children!
        for child in node.get("children", []) or node.get("Children", []):
            extract_nodes(child, node_path)

    extract_nodes(master_tree)
    
    vector_matrix = np.array(vector_list)
    print(f"✅ Memory Online: Loaded {len(id_list)} UI nodes into a {vector_matrix.shape} matrix.")

    return id_list, vector_matrix

# ==========================================
# NEW PHASE: LIVE CONTEXT PRUNER
# ==========================================
def get_live_context(master_list, app_name="Notepad", max_depth=4):
    print("👀 Scanning live UI state for context...")
    import uiautomation as auto
    
    # 1. Grab the active window
    app_window = auto.WindowControl(searchDepth=1, Name=app_name)
    if not app_window.Exists(0, 0):
        app_window = auto.WindowControl(searchDepth=1, ClassName="Notepad")
        if not app_window.Exists(0, 0):
            return master_list # Failsafe: if we can't find Notepad, give the AI everything

    # 2. Fast-walk the UI tree to grab currently visible IDs and Names
    visible_identifiers = set()
    try:
        # maxDepth=4 keeps the scan under 0.5 seconds!
        for control, depth in auto.WalkControl(app_window, maxDepth=max_depth):
            if control.Name:
                visible_identifiers.add(control.Name)
            if control.AutomationId:
                visible_identifiers.add(control.AutomationId)
    except:
        pass

    # 3. Prune the Master List
    live_list = []
    for node in master_list:
        # Always keep the root application node for path context
        if "->" not in node.get("path", ""):
            live_list.append(node)
            continue
            
        # If the node's Name or ID is currently on screen, it survives the filter!
        node_name = node.get("name")
        node_id = node.get("id")
        
        if (node_name and node_name in visible_identifiers) or (node_id and node_id in visible_identifiers):
            live_list.append(node)
            
    # Failsafe: If the filter was too aggressive (e.g., UI was loading), fallback to Master
    if len(live_list) <= 1:
        print("   ⚠️ UI scan returned empty. Falling back to Full Master Map.")
        return master_list

    print(f"   ✅ Pruned map from {len(master_list)} to {len(live_list)} active elements.")
    return live_list

# ==========================================
# PHASE 3: REASONING (PLANNING & MATH)
# ==========================================
def generate_plan(user_command, master_list, active_list):
    print("🤔 Reading the UI Map and generating a physical plan...")
    
    # Extract paths for both the entire app and the live screen
    master_paths = [item.get("path") for item in master_list if item.get("path")]
    active_paths = [item.get("path") for item in active_list if item.get("path")]
    
    prompt = f"""
    You are an expert UI automation planner modeling human-computer interaction for a Windows application.
    The user has given you a command: "{user_command}"
    
    FULL APPLICATION MAP (All possible destinations in the app):
    {master_paths}
    
    CURRENTLY VISIBLE ON SCREEN (Your exact current location):
    {active_paths}
    
    CRITICAL REASONING RULES:
    1. "The Unbroken Chain Rule" (State-Aware Pathing): 
       - LLMs are prone to hallucinating visibility. You MUST strictly verify the array!
       - For EVERY node in the target path, starting from the root, you must ask: "Is exactly this string in the CURRENTLY VISIBLE list?"
       - YOU MUST strictly use this exact format in your thought process: "[Node Path] - IN VISIBLE ARRAY? [Yes/No]". If you do not use this format, the system will crash!
       - ---> STRICT BOOLEAN CONSTRAINT (CRITICAL): You are FORBIDDEN from using logic like "implied visibility" or "effectively visible." If the EXACT path string is not physically present in the visible array, the answer is NO. Period. <---
       - If NO, you must immediately STOP. The chain is broken. Do not check any further nodes.
       - THE "MINIMAL PATH" RULE: You MUST start your action plan EXACTLY at the LAST VISIBLE NODE right before the break. NEVER generate click steps for any nodes that come *before* this last visible node. 
       - BRIDGE THE GAP: After your first click on the last visible node, you MUST generate a sequential 'click' step for EVERY missing intermediate parent node in the path to physically open all closed outer doors. **CRITICAL EXCEPTION:** Do NOT generate a 'click' step for the *final* target container node (the specific one receiving the 'click_child' action).
       - EXACT STRING REQUIREMENT: When outputting the "intent", you MUST copy and paste the EXACT string from the FULL MAP.
       - EXCEPTION: NEVER generate a click step for the root application window node.

    2. "The Dynamic Container Rule (ALWAYS ACTIVE)": If the user wants to interact with a Tab, Font, List Item, Theme, or any child of a dynamic container, you MUST use the container. Target the exact path of the INTERACTIVE PARENT container.
       -> THE SINGLE-ACTION CONTAINER RULE (CRITICAL): This rule ONLY applies to the FINAL target container holding the item (e.g., the specific 'Family' ComboBox). You MUST still generate standard 'click' steps for outer parent menus/expanders (like 'Font -> Font') to physically reveal the final container if it is hidden. However, once you reach the final container, apply 'click_child' directly to it. DO NOT generate a preceding 'click' step for that final container itself.
       -> THE DUPLICATE NODE TRAP: In Windows UI, node names often repeat sequentially (e.g., 'App theme -> App theme' or 'Font -> Font'). These represent the EXACT SAME physical button! If your target container path contains a duplicate name, DO NOT generate a 'click' step for the first one, and a 'click_child' for the second. Just use a single 'click_child' for the container.
       -> THE SIBLING COMBOBOX RULE: In settings menus (like Font), the Family, Style, and Size dropdowns are usually SIBLINGS, not children of each other. Do NOT click 'Family' to try to reach 'Size'. Target 'Size' directly.
       -> THE GHOST NODE TRAP: NEVER target nodes ending in '-> Close' or 'Light Dismiss' to navigate deeper into a menu. These are invisible OS overlays that force menus to shut!
       -> CRITICAL: DO NOT target invisible structural wrappers (like 'RadioButtonGroup', 'InnerRepeater', or 'ScrollViewer') as the container. Target the main UI element a human would click.
       -> Set action to 'click_child' and put the target item name in the payload.
       -> STRICT NEGATIVE CONSTRAINT: NEVER use the 'type' action for selecting themes, fonts, tabs, or dropdown items. You MUST use 'click_child'. 'type' is ONLY for dialog boxes and blank text fields.
       -> You MUST use 'click_child' EVEN IF the specific child item is explicitly listed in the map!

    3. "The Dialog Macro Rule": For invisible popups (like tables), target the button that opens it, set action to 'type', and use keyboard macros.
    
    4. "The Efficiency Rule": If you find multiple paths that achieve the user's goal, ALWAYS choose the path with the fewest steps. Direct buttons on the main UI are always preferred over nested menu items.
    
    OUTPUT FORMAT:
    You must output a single JSON object with TWO keys:
    1. "thought_process": You MUST perform a Boolean Verification. List the path nodes sequentially and explicitly state "IN VISIBLE ARRAY? [Yes/No]" for each. State exactly where the chain breaks. 
    2. "plan": A sequential JSON array of action objects.
       - "intent": The EXACT, FULL BREADCRUMB PATH of the target node directly from the provided list. Do NOT just use the node name.
       - "action": strictly "click", "type", or "click_child".
       - "payload": If "type" or "click_child", provide the payload. If "click", output null.

    Example Output format for changing a font to "century":
    {{
        "thought_process": "Target path: Notepad -> Settings -> Font -> Family. Sequential check:\n1. 'Notepad -> Settings' - IN VISIBLE ARRAY? Yes.\n2. 'Notepad -> Settings -> Font' - IN VISIBLE ARRAY? No. STOP HERE. The chain is broken at 'Font'. The last visible node is 'Settings'. Following the Minimal Path Rule, I will start my plan by clicking 'Settings'. Then, to Bridge The Gap, I MUST click the missing intermediate outer door 'Notepad -> Settings -> Font'. Because 'Font -> Font' is a duplicate node trap, I will not generate a click for the duplicate. Finally, obeying the Single-Action Container Rule, I will NOT generate a raw click for the final 'Family' container, but will only target the final container 'Notepad -> Settings -> Font -> Family' with click_child.",
        "plan": [
            {{"intent": "Notepad -> Settings", "action": "click", "payload": null}},
            {{"intent": "Notepad -> Settings -> Font", "action": "click", "payload": null}},
            {{"intent": "Notepad -> Settings -> Font -> Family", "action": "click_child", "payload": "century"}}
        ]
    }}
    """
    
    response = planner_model.generate_content(prompt)
    raw_output = response.text
    
    # ---> THE ROBUST JSON PARSER PATCH <---
    # Search for the first '{' and the last '}' to extract only the JSON object
    match = re.search(r'\{.*\}', raw_output, re.DOTALL)
    
    if match:
        clean_json_string = match.group(0)
        try:
            return json.loads(clean_json_string)
        except json.JSONDecodeError as e:
            print(f"❌ JSON Parsing Error: {e}")
            print(f"Raw Output was: \n{raw_output}")
            return {"thought_process": "JSON Error", "plan": []}
    else:
        print("❌ Error: AI did not return a valid JSON object.")
        print(f"Raw Output was: \n{raw_output}")
        return {"thought_process": "JSON Error", "plan": []}

def get_embedding(text):
    """Converts a text string into a 768-dimensional mathematical vector."""
    result = genai.embed_content(
        model="models/gemini-embedding-001",
        content=text,
        task_type="semantic_similarity"
    )
    return result['embedding']

def find_fastest_match(query_vector, id_list, vector_matrix):
    q = np.array(query_vector)
    
    dot_products = np.dot(vector_matrix, q)
    norms_matrix = np.linalg.norm(vector_matrix, axis=1)
    norm_q = np.linalg.norm(q)
    scores = dot_products / (norms_matrix * norm_q)
    
    best_index = np.argmax(scores)
    winning_target = id_list[best_index] # This is now our {id, name} dictionary
    best_score = scores[best_index]

    if best_score > 0.60:
        return winning_target, best_score
    return None, best_score





# ==========================================
# PHASE 4: THE PHYSICAL ACTUATOR
# ==========================================
def find_live_element(target, app_name="Notepad", timeout=3.0):
    import re
    app_window = auto.WindowControl(searchDepth=1, Name=app_name)
    if not app_window.Exists(0, 0):
        app_window = auto.WindowControl(searchDepth=1, ClassName="Notepad")
        if not app_window.Exists(0, 0): return None

    auto_id = target.get("id") or ""
    raw_name = target.get("name") or ""
    auto_type = target.get("type") or ""

    GENERIC_IDS = ["Expander", "Button", "ListItem", "ComboBox", "RadioButtonGroup", "InternalExpander", "Group", "MenuItem"]

    # 1. ---> THE NAME OVERRIDE PATCH (Combats useless database names) <---
    auto_name = raw_name
    if target.get("path"):
        path_parts = target.get("path").split("->")
        path_last = path_parts[-1].strip()
        if path_last in GENERIC_IDS or path_last == auto_id:
            if len(path_parts) > 1:
                path_last = path_parts[-2].strip()
                
        if not auto_name or auto_name in GENERIC_IDS or auto_name == auto_id:
            auto_name = path_last
            print(f"   🧠 Name Override: Extracted '{auto_name}' from path to replace generic name.")

    search_name_lower = auto_name.lower() if auto_name else ""

    # ---> THE UPWARD RESOLUTION PATCH <---
    def resolve_to_parent(element):
        if auto_id in GENERIC_IDS and element.ControlTypeName:
            type_name = element.ControlTypeName
            if "Text" in type_name or "Image" in type_name or "Pane" in type_name:
                try:
                    parent = element.GetParentControl()
                    for _ in range(6): 
                        if parent and parent.AutomationId == auto_id:
                            print(f"   ⬆️ Upward Resolution: Snapped to parent '{auto_id}' from child text.")
                            return parent
                        parent = parent.GetParentControl()
                except:
                    pass
        return element

    # 2. ---> THE TRIPLE MATCH DISAMBIGUATION PATCH <---
    if auto_id in GENERIC_IDS and search_name_lower:
        for i in range(1, 15): 
            try:
                candidate = app_window.Control(searchDepth=0xFFFFFFFF, AutomationId=auto_id, foundIndex=i)
                if not candidate.Exists(0.1, 0):
                    break 
                
                # Check Type
                if auto_type and candidate.ControlTypeName:
                    if auto_type not in candidate.ControlTypeName and candidate.ControlTypeName not in auto_type:
                        continue 

                # Check Name on candidate
                if candidate.Name and search_name_lower in candidate.Name.lower():
                    print(f"   🎯 FOUND VIA DISAMBIGUATION: Holy Trinity Match (Name) on instance {i}")
                    return candidate
                    
                # Peek inside candidate's children (Deep WinUI 3 scan)
                found = False
                for child, depth in auto.WalkControl(candidate, maxDepth=6):
                    if child.Name and search_name_lower in child.Name.lower():
                        found = True
                        break
                
                if found:
                    print(f"   🎯 FOUND VIA DISAMBIGUATION: Holy Trinity Match (Child Peek) on instance {i}")
                    return candidate
            except:
                pass

    # 3. Strict Holy Trinity Match
    if auto_id and auto_name:
        element = app_window.Control(searchDepth=0xFFFFFFFF, AutomationId=auto_id, Name=auto_name)
        if element.Exists(0.5, 0.1): 
             print(f"   🎯 FOUND VIA STRICT DUAL MATCH")
             return resolve_to_parent(element)

    # 4. Strict Name Match FIRST (Names are unique)
    if auto_name:
        element = app_window.Control(searchDepth=0xFFFFFFFF, Name=auto_name)
        if element.Exists(1.0, 0.1): 
             print(f"   🎯 FOUND VIA STRICT NAME")
             return resolve_to_parent(element)

    # 5. Fuzzy Regex Search 
    if auto_name:
        safe_name = re.escape(auto_name) 
        fuzzy_element = app_window.Control(searchDepth=0xFFFFFFFF, RegexName=f"(?i).*{safe_name}.*")
        if fuzzy_element.Exists(1.0, 0.1): 
             print(f"   🎯 FOUND VIA FUZZY REGEX")
             return resolve_to_parent(fuzzy_element)

    # 6. Strict ID Only (DANGEROUS FOR GENERICS)
    if auto_id:
        if auto_id in GENERIC_IDS:
            print(f"   ⚠️ Refusing to blindly click the first '{auto_id}' because it causes UI collisions.")
        else:
            element = app_window.Control(searchDepth=0xFFFFFFFF, AutomationId=auto_id)
            if element.Exists(0.5, 0.1): 
                print(f"   🎯 FOUND VIA STRICT ID")
                return element

    # 7. Fallback to Desktop Root
    desktop_root = auto.GetRootControl()
    if auto_id and auto_name:
        floating = desktop_root.Control(searchDepth=0xFFFFFFFF, AutomationId=auto_id, Name=auto_name)
        if floating.Exists(timeout, 0.2): 
            print(f"   🎯 FOUND VIA DESKTOP FALLBACK")
            return floating

    return None

def safe_expand_and_click_child(live_element, payload):
    import time
    import re
    import uiautomation as auto
    
    display_name = live_element.Name if live_element.Name else live_element.AutomationId
    print(f"🔍 Accessing dynamic container '{display_name}'...")
    
    payload_lower = str(payload).lower().strip()
    clean_payload_words = re.sub(r'[^a-zA-Z0-9\s]', '', payload_lower).split()
    is_already_expanded = False
    
    # ==========================================
    # PHASE 1: PRE-SCAN (Look Before You Leap)
    # ==========================================
    try:
        for child, depth in auto.WalkControl(live_element, maxDepth=4):
            if child.Name and payload_lower in child.Name.lower():
                rect = child.BoundingRectangle
                if rect.width() > 0 and rect.height() > 0:
                    is_already_expanded = True
                    print(f"   ✅ Pre-Scan successful: '{child.Name}' is already visible. Bypassing toggle!")
                    break
    except: pass

    # ==========================================
    # PHASE 2: CONDITIONAL EXPANSION
    # ==========================================
    if not is_already_expanded:
        # Check native state just in case
        try:
            ec_pattern = live_element.GetExpandCollapsePattern()
            if ec_pattern and ec_pattern.ExpandCollapseState == auto.ExpandCollapseState.Expanded:
                is_already_expanded = True
        except: pass

    if not is_already_expanded and live_element.ControlTypeName in ["ComboBoxControl", "GroupControl", "MenuItemControl", "ButtonControl", "PaneControl"]:
        print("   🔽 Menu closed. Expanding container safely...")
        success_expand = False
        
        try:
            live_element.GetExpandCollapsePattern().Expand()
            success_expand = True
            print("   ✅ Expanded natively via COM API.")
        except: pass
            
        if not success_expand:
            if live_element.ControlTypeName == "ButtonControl":
                try:
                    live_element.Click()
                    print("   ✅ Expanded via Flyout Mouse Click.")
                except: pass
            else:
                try:
                    live_element.SetFocus()
                    time.sleep(0.3)
                    if live_element.ControlTypeName == "ComboBoxControl":
                        live_element.SendKeys('{Alt}{Down}') 
                    else:
                        live_element.SendKeys('{Space}')
                    print("   ✅ Expanded via Keyboard Strike.")
                except:
                    live_element.Click() # Absolute failsafe
                    
        time.sleep(1.2) # Wait for animation

    print(f"🔍 Hunting for item matching '{payload}'...")

    # ==========================================
    # PHASE 3: COMBOBOX FAST-TRACK
    # ==========================================
    if live_element.ControlTypeName == "ComboBoxControl":
        print(f"⚡ ComboBox detected. Using native text-routing...")
        try:
            val_pattern = live_element.GetValuePattern()
            if val_pattern and not val_pattern.IsReadOnly:
                val_pattern.SetValue(str(payload))
                live_element.SendKeys('{Enter}')
                print(f"✅ Programmatically injected '{payload}' into UI state.")
                return True
        except: pass
        
        auto.SendKeys(str(payload) + '{Enter}', interval=0.02)
        print(f"✅ Natively typed '{payload}'.")
        time.sleep(1.0)
        return True

    # ==========================================
    # PHASE 4: TIERED SCORING & SELECTION
    # ==========================================
    def score_match(child_name, payload_str, word_list):
        child_lower = child_name.lower().strip()
        if child_lower == payload_str: return 100
        clean_child = re.sub(r'[^a-zA-Z0-9\s_]', ' ', child_lower)
        child_words = clean_child.split()
        
        matched_whole_words = sum(1 for word in word_list if word in child_words)
        if matched_whole_words == len(word_list) and len(word_list) > 0: return 80 + matched_whole_words
            
        matched_stems = 0
        for word in word_list:
            stemmed = word[:-1] if word.endswith('s') else word
            if any(cw.startswith(stemmed) for cw in child_words): matched_stems += 1
        if matched_stems == len(word_list) and len(word_list) > 0: return 20 + matched_stems
        return 0

    best_match = None
    best_score = 0

    # Search children and siblings
    try:
        for child, depth in auto.WalkControl(live_element, maxDepth=3):
            if child.Name:
                score = score_match(child.Name, payload_lower, clean_payload_words)
                if score > best_score: best_score, best_match = score, child
                if best_score == 100: break
                
        parent = live_element.GetParentControl()
        if parent and best_score < 100:
            for child, depth in auto.WalkControl(parent, maxDepth=3):
                if child.Name:
                    score = score_match(child.Name, payload_lower, clean_payload_words)
                    if score > best_score: best_score, best_match = score, child
                    if best_score == 100: break
    except: pass

    # Search detached desktop popups
    if not best_match or best_score < 20:
        desktop = auto.GetRootControl()
        for top_level in desktop.GetChildren():
            if not top_level.Exists(0,0) or top_level.IsOffscreen: continue
            try:
                for child, depth in auto.WalkControl(top_level, maxDepth=8):
                    if child.Name:
                        score = score_match(child.Name, payload_lower, clean_payload_words)
                        if score > best_score: best_score, best_match = score, child
                        if best_score == 100: break
            except: pass
            if best_score == 100: break

    # Execution
    if best_match and best_score >= 20:
        print(f"✅ Found dynamic item: '{best_match.Name}' (Score: {best_score}). Clicking...")
        try:
            best_match.GetInvokePattern().Invoke()
        except:
            best_match.Click()
        return True
    
    print(f"❌ Error: Could not find item '{payload}'.")
    if live_element.ControlTypeName in ["ComboBoxControl", "GroupControl", "MenuItemControl"]:
        live_element.SendKeys('{Esc}') # Cleanup
    return False

# ==========================================
# PHASE 5: THE MAIN EVENT LOOP
# ==========================================
if __name__ == "__main__":
    print("========================================")
    print("   🤖  Voice RPA Agent   ")
    print("========================================\n")
    
    print("⏳ Loading UI Matrix Database...")
    json_path = r"C:\Users\Hp\OneDrive\Desktop\project7\Shadow_Trees\Notepad_weaponized_tree.json"
    MASTER_ID_LIST, MASTER_MATRIX = load_matrix_database(json_path)
    
    input("\n🎯 SETUP: Open a blank Notepad window, then press ENTER to start...")

    # Step 2: The Infinite Run-Time Loop
    while True:
        # A. Listen
        command = listen_for_command()
        
        # B. Handle Silence or Exits
        if not command:
            continue
        if "exit" in command.lower() or "shut down" in command.lower():
            print("👋 Shutting down the Agent. Great work today!")
            break

        # C. Execute Synchronously (The AI Planner)
        try:
            print("\n🚀 Initiating AI Physical Execution...")
            
            # ---> THE ENTERPRISE UPGRADE: Filter the map dynamically! <---
            ACTIVE_ID_LIST = get_live_context(MASTER_ID_LIST)
            
            # ---> Pass BOTH the MASTER map (for planning) and ACTIVE map (for context) <---
            ai_response = generate_plan(command, MASTER_ID_LIST, ACTIVE_ID_LIST)
            
            # ---> NEW: Print the AI's internal monologue to the terminal <---
            print(f"\n🧠 AI Thought Process: {ai_response.get('thought_process', 'No thoughts provided.')}\n")
            
            # ---> NEW: Extract the actual array of actions <---
            plan_array = ai_response.get("plan", [])
            
            for step_num, step in enumerate(plan_array):
                intent = step["intent"]
                action = step["action"]
                payload = step["payload"]
                
                print(f"--- Step {step_num + 1}: {intent} ---")
                
                target = None
                score = 1.00 # Perfect confidence for a direct text match
                
                # ---> THE UPGRADE: 1. Direct Path Lookup (100% Collision-Proof) <---
                for node in MASTER_ID_LIST:
                    # We match the exact unique path, making it impossible to grab the wrong node!
                    if intent == node.get("path"):
                        target = node
                        break
                
                # Fallback to name/id if the AI hallucinated and didn't output a path
                if not target:
                    for node in MASTER_ID_LIST:
                        if intent == node.get("name") or intent == node.get("id"):
                            target = node
                            break
                
                # ---> THE UPGRADE: 2. Semantic Fallback (Vector Math) <---
                if not target:
                    print(f"   ⚠️ Exact lookup failed. Falling back to Semantic Math...")
                    query_vector = get_embedding(intent)
                    target, score = find_fastest_match(query_vector, MASTER_ID_LIST, MASTER_MATRIX)
                
                # Check if the dictionary is missing BOTH an ID and a Name using .get()
                if not target or (not target.get("id") and not target.get("name")):
                    print(f"❌ Failed: AI could not map '{intent}' to the UI. (Score: {score:.2f})")
                    break
                    
                # For printing neatly to the terminal
                display_name = target.get("id") if target.get("id") else f'Name: "{target.get("name")}"'
                print(f"✅ Routed to: {display_name} (Confidence: {score:.2f})")
                
                # Physical Execution
                live_element = find_live_element(target)
                if not live_element:
                    print(f"❌ Physical Error: '{display_name}' is not currently visible on screen. It might be hidden.")
                    break
                    
                # ---> THE UPGRADE: Invincible & State-Aware Execution <---
                if action == "click":
                    print("🖱️ Executing Click...")
                    
                    # ---> THE INTERNAL EXPANDER FIX <---
                    if "internalexpander" in live_element.AutomationId.lower():
                        print("   ✅ Ignoring 'InternalExpander' to prevent double-tap menu collapse!")
                        time.sleep(0.2)
                        continue # Skip this fake wrapper entirely!
                    
                    # ---> THE SMART TOGGLE PATCH: Check if already open! <---
                    try:
                        ec_pattern = live_element.GetExpandCollapsePattern()
                        if ec_pattern and ec_pattern.ExpandCollapseState == auto.ExpandCollapseState.Expanded:
                            print("   ✅ Element is already expanded! Skipping click to avoid accidentally closing it.")
                            time.sleep(0.2)
                            continue # Skip the rest of this loop iteration and move directly to the next Step!
                    except:
                        pass
                        
                    # Step 1: Force Windows to physically scroll the element into view!
                    try:
                        scroll_pattern = live_element.GetScrollItemPattern()
                        if scroll_pattern:
                            scroll_pattern.ScrollIntoView()
                            time.sleep(0.4)
                    except:
                        pass
                        
                    # Step 2: Attempt Programmatic Invocation (No mouse required)
                    success = False
                    try:
                        exp_pattern = live_element.GetExpandCollapsePattern()
                        if exp_pattern:
                            exp_pattern.Expand()
                            success = True
                    except:
                        pass
                        
                    if not success:
                        try:
                            inv_pattern = live_element.GetInvokePattern()
                            if inv_pattern:
                                inv_pattern.Invoke()
                                success = True
                        except:
                            pass
                            
                    
                    # ---> THE NEW PATCH: The Focus-Aware Structural Bypass <---
                    is_layout_only = False
                    if live_element.ControlTypeName in ["PaneControl", "TextControl", "ImageControl"]:
                        is_layout_only = True
                    elif live_element.ControlTypeName == "GroupControl" or live_element.AutomationId == "Expander":
                        can_focus = True
                        try:
                            can_focus = getattr(live_element, 'IsKeyboardFocusable', True)
                        except:
                            pass
                        if not can_focus:
                            is_layout_only = True

                    if not success and is_layout_only:
                        print(f"   ⚠️ '{display_name}' flagged as virtualized. BANNING RAW MOUSE COORDINATES...")
                        
                        # ---> CRITICAL FIX 1: NATIVE EXPAND API <---
                        try:
                            ec_pattern = live_element.GetExpandCollapsePattern()
                            if ec_pattern:
                                ec_pattern.Expand()
                                success = True
                                print("   ✅ Expanded natively via COM API. Mouse bypassed!")
                                time.sleep(0.5)
                        except:
                            pass
                            
                        # ---> CRITICAL FIX 2: NATIVE INVOKE API <---
                        if not success:
                            try:
                                inv_pattern = live_element.GetInvokePattern()
                                if inv_pattern:
                                    inv_pattern.Invoke()
                                    success = True
                                    print("   ✅ Invoked natively via COM API. Mouse bypassed!")
                                    time.sleep(0.5)
                            except:
                                pass

                        # ---> CRITICAL FIX 3: THE KEYBOARD STRIKE (NO MOUSE ALLOWED) <---
                        if not success:
                            try:
                                live_element.SetFocus()
                                time.sleep(0.4) # Wait for WinUI 3 to finish scrolling
                                # Send a direct Spacebar command to "click" the focused element safely
                                live_element.SendKeys('{Space}')
                                success = True
                                print("   ✅ Triggered via focused keyboard strike. Mouse bypassed!")
                                time.sleep(0.5)
                            except:
                                pass
                                
                        # We force success to True so it skips the spacebar sniper at the very bottom!
                        success = True

                    # ---> THE MENU COLLAPSE PATCH <---
                    # If it's a menu item and native invoke failed, DO NOT use SetFocus. 
                    # SetFocus will instantly collapse the WinUI 3 dropdown! Force a raw mouse click.
                    if not success and live_element.ControlTypeName == "MenuItemControl":
                        print("   ⚠️ Menu item detected. Forcing physical mouse click to prevent menu collapse...")
                        live_element.Click()
                        success = True
                            
                    # Step 3: The "Keyboard Sniper" Fallback
                    if not success:
                        print("   ⚠️ OS blocked programmatic signal. Using safe keyboard routing...")
                        try:
                            # SetFocus forces the Windows UI to lock onto the element and scroll it into view
                            live_element.SetFocus()
                            time.sleep(0.3)
                            
                            # Pressing the Spacebar physically activates the button without using X/Y coordinates!
                            live_element.SendKeys('{Space}')
                            success = True
                        except Exception as e:
                            print(f"   ⚠️ Keyboard routing failed. Attempting raw physical click...")
                            # Absolute last resort
                            live_element.Click()
                            
                    # ---> THE ANIMATION PATCH: Let the WinUI 3 menus finish expanding! <---
                    time.sleep(0.6)
                    
                # ==========================================
                # ---> THE SMART TYPE ROUTER (MERGED) <---
                # ==========================================
                elif action == "type" and payload:
                    print(f"⌨️ Injecting Payload: '{payload}'...")
                    str_payload = str(payload)
                    
                    # Force focus to the text box first
                    try:
                        live_element.SetFocus()
                    except:
                        live_element.Click() 
                    time.sleep(0.2)

                    # ROUTE A: SETTINGS FIELDS (ComboBoxes) -> Clear-and-Replace
                    # ROUTE A: SETTINGS FIELDS (ComboBoxes) -> Clear-and-Replace
                    if live_element.ControlTypeName == "ComboBoxControl" or "Size" in display_name:
                        success_type = False
                        
                        # Try ValuePattern for an instant, clean overwrite
                        try:
                            val_pattern = live_element.GetValuePattern()
                            if val_pattern and not val_pattern.IsReadOnly:
                                val_pattern.SetValue(str_payload)
                                live_element.SendKeys('{Enter}') 
                                success_type = True
                                print("   ✅ Programmatically replaced value directly into UI memory.")
                        except:
                            pass
                            
                        # ---> CRITICAL FIX: The Stutter-Step Clear <---
                        if not success_type:
                            print("   ⏳ Executing Stutter-Step Clear to bypass UI lag...")
                            # 1. Guarantee the keyboard cursor is blinking inside the box
                            live_element.SetFocus()
                            time.sleep(0.2)
                            
                            # 2. Highlight everything and give the OS a split second to draw the blue highlight
                            auto.SendKeys('{Ctrl}a')
                            time.sleep(0.15) 
                            
                            # 3. Delete it and give the OS a split second to clear the box
                            auto.SendKeys('{Delete}')
                            time.sleep(0.15) 
                            
                            # 4. Type the new number and lock it in
                            auto.SendKeys(str_payload + '{Enter}', interval=0.05)
                            print("   ✅ Keyboard injected cleanly via Stutter-Step Clear.")

                    # ROUTE B: MAIN TEXT DOCUMENT -> Append & Paste (Your Original Logic!)
                    else:
                        # 1. Force the cursor to jump to the absolute end of the document!
                        live_element.SendKeys('{Ctrl}{End}')
                        time.sleep(0.1)
                        
                        # 2. Add a clean new line so dictations don't mash together
                        live_element.SendKeys('{Enter}')
                        time.sleep(0.1)
                        
                        # 3. Load the dictated text directly into the Windows Clipboard
                        auto.SetClipboardText(str_payload) 
                        
                        # 4. Fire the universal Paste command! 
                        live_element.SendKeys('{Ctrl}v') 
                        print("   ✅ Text pasted cleanly at the end of the document.")
                        
                    time.sleep(0.5)
                    
                
                

                # ---> THE ULTIMATE DYNAMIC CONTAINER LOGIC (MERGED) <---
                elif action == "click_child" and payload:
                    success = safe_expand_and_click_child(live_element, payload)
                    if not success:
                        break # Stop execution if we couldn't find the child
                # -----------------------------------------
                # -----------------------------------------
            print("🏁 Task Complete. Waiting for next command...\n")
            
        except Exception as e:
             print(f"❌ System Crash during execution: {e}\n")