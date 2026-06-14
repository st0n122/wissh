import json
import os
import time

import google.generativeai as genai

genai.configure(api_key="AIzaSyDgdmMGkM3c5j_Q-j3lhiUyyKzZkOoFg5U")

# Initialize both models
text_model = genai.GenerativeModel("gemini-2.5-flash")

# --- RATE LIMITER CONFIGURATION ---
# 700 requests / 60 seconds = ~0.0857 seconds per request. 
# We use 0.086 as our safe minimum interval.
MIN_REQUEST_INTERVAL = 0.086
LAST_API_CALL_TIME = 0.0

def enforce_rate_limit():
    """Pauses the script just long enough to stay under 700 requests/minute."""
    global LAST_API_CALL_TIME
    current_time = time.time()
    time_since_last_call = current_time - LAST_API_CALL_TIME
    
    if time_since_last_call < MIN_REQUEST_INTERVAL:
        sleep_time = MIN_REQUEST_INTERVAL - time_since_last_call
        time.sleep(sleep_time)
        
    LAST_API_CALL_TIME = time.time()
# ----------------------------------

def get_embedding(text, max_retries=3):
    """Generates the vector embedding using the latest Gemini Embedding model."""
    # Safety catch: Don't try to embed empty strings
    if not text or not text.strip():
        return None

    for attempt in range(max_retries):
        try:
            enforce_rate_limit()
            result = genai.embed_content(
                model="models/gemini-embedding-001", # <--- THE UPGRADE IS HERE
                content=text,
                task_type="semantic_similarity"
            )
            return result['embedding']
            
        except Exception as e:
            print(f"⚠️ Warning: Embedding failed for '{text[:20]}...' (Attempt {attempt + 1}/{max_retries})")
            print(f"   Error: {e}")
            
            if attempt < max_retries - 1:
                # Exponential backoff: Wait 2 seconds, then 4 seconds...
                sleep_time = 2 ** (attempt + 1)
                print(f"   Retrying in {sleep_time} seconds...")
                time.sleep(sleep_time)
            else:
                print("❌ Max retries reached. Returning null.")
                return None

def extract_taggable_nodes(node, node_list, counter=[0]):
    """Flattens the tree and assigns temp IDs."""
    if node.get("control_type") not in ["PaneControl", "WindowControl", "ScrollBarControl"]:
        temp_id = f"node_{counter[0]}"
        counter[0] += 1
        node["_temp_id"] = temp_id 
        node_list.append({
            "id": temp_id,
            "name": node.get("name"),
            "control_type": node.get("control_type"),
            "automation_id": node.get("automation_id")
        })
    for child in node.get("children", []):
        extract_taggable_nodes(child, node_list, counter)

def inject_semantics(node, ai_responses):
    """
    Finds the temp ID, grabs the text purpose, 
    GENERATES THE EMBEDDING IN-LINE, and injects both.
    """
    temp_id = node.get("_temp_id")
    
    if temp_id and temp_id in ai_responses:
        purpose_text = ai_responses[temp_id]
        
        # --- THE IN-LINE PROCESSING (Option 2) ---
        print(f"Embedding: {purpose_text}")
        vector_data = get_embedding(purpose_text)
        
        # We replace the null field with a rich semantic object
        node["semantic_data"] = {
            "purpose": purpose_text,
            "vector": vector_data
        }
        del node["_temp_id"] 
        
    elif "_temp_id" in node:
        # If it's a structural node we skipped, just give it a null object
        node["semantic_data"] = None
        del node["_temp_id"]

    for child in node.get("children", []):
        inject_semantics(child, ai_responses)

def build_weaponized_tree(input_path, output_path, app_name):
    print("Starting pipeline...")
    with open(input_path, 'r', encoding='utf-8') as f:
        master_tree = json.load(f)

    nodes_to_tag = []
    extract_taggable_nodes(master_tree, nodes_to_tag)
    
    prompt = f"""
You are an expert UI Automation Assistant analyzing the application: {app_name}. 

Task: Deduce the exact functional purpose of each provided UI node.

For every node in the data, internally evaluate the following questions before deciding on the final purpose:
1. "Given this node's name, type, and automation ID, what is it actually doing in the context of {app_name}?"
2. "How might a user interact with this particular node to achieve a goal?"

Constraint: Synthesize your answers into a single, short, imperative sentence (e.g., "Saves the current file", "Opens the settings menu").

Output exactly a flat JSON dictionary where the keys are the node "id" and the values are your synthesized purpose: {{"id": "purpose"}}. 

Data: {json.dumps(nodes_to_tag)}
"""
    
    print("1. Asking Gemini to generate text purposes...")
    enforce_rate_limit()  # <-- Throttle injected here for the text model
    response = text_model.generate_content(
        prompt, 
        generation_config={"response_mime_type": "application/json"}
    )
    purpose_mapping = json.loads(response.text)
    
    print("2. Generating vector embeddings and injecting into tree...")
    # This function handles the in-line embedding and hierarchy preservation
    inject_semantics(master_tree, purpose_mapping)
    
    print("3. Saving execution-ready JSON...")
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(master_tree, f, indent=4, ensure_ascii=False)
        
    print("Pipeline Complete.")

# Execution
if __name__ == "__main__":
    # Point input to the exact file in your folder
    INPUT_FILE = "shadow_tree/shadow_tree.json" 
    
    # Define where you want the weaponized version saved
    OUTPUT_FILE = "Shadow_Trees/Notepad_weaponized_tree.json"
    
    build_weaponized_tree(INPUT_FILE, OUTPUT_FILE, "Notepad")