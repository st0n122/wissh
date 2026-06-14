import json
import os
import time
from datetime import datetime
import uiautomation as auto

# ==========================================
# 1. PRUNING CONFIGURATION
# ==========================================
# UPGRADE: Added GroupControl and TreeItemControl to catch Windows 11 Accordion menus
INTERACTIVE_TYPES = [
    "ButtonControl", "MenuItemControl", "TabItemControl",
    "EditControl", "DocumentControl", "CheckBoxControl",
    "RadioButtonControl", "ComboBoxControl", "ListControl",
    "ListItemControl", "HyperlinkControl", "GroupControl", 
    "TreeItemControl"
]

def is_interactive(control):
    """Determines if a UI node is actually useful for the AI to see."""
    if not control.Name and not control.AutomationId:
        return False
    return control.ControlTypeName in INTERACTIVE_TYPES

# ==========================================
# 2. ITERATIVE DFS ENGINE & STATE-DIFFING
# ==========================================
def build_shadow_tree(root_control):
    print(f"Starting crawl for: {root_control.Name}")
    
    shadow_tree = []
    # Stack stores: (UI_Control, Parent_List, Action_Taken)
    stack = [(root_control, shadow_tree, None)]
    visited_runtime_ids = set()
    
    # Grab the Process ID (PID) so we only look at windows belonging to THIS app
    app_pid = root_control.ProcessId
    desktop = auto.GetRootControl()

    while stack:
        current_ctrl, parent_list, action_taken = stack.pop()

        if action_taken is None:
            runtime_id = str(current_ctrl.GetRuntimeId())
            if runtime_id in visited_runtime_ids:
                continue
            visited_runtime_ids.add(runtime_id)

            # --- THE PRUNING MAGIC ---
            is_valid_node = is_interactive(current_ctrl) or (current_ctrl == root_control)

            if is_valid_node:
                node_data = {
                    "name": current_ctrl.Name,
                    "control_type": current_ctrl.ControlTypeName,
                    "automation_id": current_ctrl.AutomationId,
                    "is_offscreen": current_ctrl.IsOffscreen,
                    "gemini_purpose": None,  
                    "children": []
                }
                parent_list.append(node_data)
                target_for_children = node_data["children"]
            else:
                target_for_children = parent_list

            opened_menu = False
            children = []

            # --- PRE-INTERACTION: The Universal Snapshot ---
            # We snapshot both the App Root and the Desktop to catch Win11 and Win32 popups
            app_children_before = {str(c.GetRuntimeId()) for c in root_control.GetChildren()}
            desktop_before = {str(w.GetRuntimeId()) for w in desktop.GetChildren() if w.ProcessId == app_pid}

            # --- STRATEGY 1: ExpandCollapse ---
            try:
                expand_pattern = current_ctrl.GetExpandCollapsePattern()
                if expand_pattern and expand_pattern.ExpandCollapseState == auto.ExpandCollapseState.Collapsed:
                    display_name = current_ctrl.Name or current_ctrl.AutomationId or "Unknown Node"
                    print(f"🔽 Expanding: {display_name}")
                    
                    expand_pattern.Expand()
                    time.sleep(0.5)  
                    stack.append((current_ctrl, parent_list, "expanded"))
                    opened_menu = True
            except Exception:
                pass

            # --- STRATEGY 2: Invoke (Buttons that spawn Menus OR Windows) ---
            if not opened_menu and current_ctrl.ControlTypeName == "ButtonControl":
                name_lower = current_ctrl.Name.lower()
                id_lower = current_ctrl.AutomationId.lower()
                
                if "options" in name_lower or "overflow" in id_lower or "menu" in id_lower or "settings" in name_lower:
                    try:
                        invoke_pattern = current_ctrl.GetInvokePattern()
                        if invoke_pattern:
                            display_name = current_ctrl.Name or current_ctrl.AutomationId or "Unknown Node"
                            print(f"⚡ Invoking: {display_name}")
                            
                            invoke_pattern.Invoke()
                            time.sleep(0.8) # Give OS time to spawn a heavy window
                            stack.append((current_ctrl, parent_list, "invoked"))
                            opened_menu = True
                    except Exception:
                        pass

            # --- POST-INTERACTION: The Snapshot Comparison (State-Diffing) ---
            if opened_menu:
                # Take the AFTER snapshot
                app_children_after = [c for c in root_control.GetChildren() if str(c.GetRuntimeId()) not in app_children_before]
                desktop_after = [w for w in desktop.GetChildren() if w.ProcessId == app_pid and str(w.GetRuntimeId()) not in desktop_before]
                
                # Anything new in either array is our target popup/window
                new_spawned_elements = app_children_after + desktop_after
                
                if new_spawned_elements:
                    display_name = current_ctrl.Name or current_ctrl.AutomationId or "Unknown Node"
                    print(f"   🔗 Caught detached popup/window spawned by: {display_name}")
                    
                    # Extract ONLY the children of the newly spawned popup(s)
                    for el in new_spawned_elements:
                        children.extend(el.GetChildren())
                    
                    # If it spawned a heavy Window, update the stack so we Alt+F4 it later
                    if any(el.ControlTypeName == "WindowControl" for el in new_spawned_elements):
                        stack.pop() # Remove the generic "invoked" action
                        stack.append((current_ctrl, parent_list, ("spawned_window", new_spawned_elements[0])))
                else:
                    # Sometimes a menu expands natively without spawning a detached popup pane
                    children = current_ctrl.GetChildren()
            else:
                # Standard non-interactive traversal
                children = current_ctrl.GetChildren()

            # Push children to stack (Using our pruned target_for_children)
            for child in reversed(children):
                stack.append((child, target_for_children, None))

        else:
            # --- BACKTRACKING (CLEANUP) ---
            if action_taken == "expanded":
                try:
                    display_name = current_ctrl.Name or current_ctrl.AutomationId or "Unknown Node"
                    current_ctrl.GetExpandCollapsePattern().Collapse()
                    time.sleep(0.2) 
                    print(f"🔼 Collapsed: {display_name}")
                except Exception:
                    pass
            
            elif action_taken == "invoked":
                current_ctrl.SendKeys('{Esc}')
                time.sleep(0.2)
                display_name = current_ctrl.Name or current_ctrl.AutomationId or "Unknown Node"
                print(f"⎋ Sent ESC to close menu: {display_name}")
                
            elif isinstance(action_taken, tuple) and action_taken[0] == "spawned_window":
                window_to_close = action_taken[1]
                try:
                    window_pattern = window_to_close.GetWindowPattern()
                    window_pattern.Close()
                    print(f"🚪 Closed spawned window via Pattern.")
                except Exception:
                    window_to_close.SetFocus()
                    window_to_close.SendKeys('{Alt}{F4}')
                    print(f"🚪 Closed spawned window via Alt+F4.")
                time.sleep(0.5)

    return shadow_tree[0] if shadow_tree else {}


# ==========================================
# 3. FILE SYSTEM
# ==========================================
def save_tree_to_folder(tree_data, app_name, save_directory):
    """
    Creates the target directory if it doesn't exist and saves the JSON.
    """
    if not os.path.exists(save_directory):
        os.makedirs(save_directory)
        print(f"Created folder: {save_directory}")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{app_name}_shadow_tree_{timestamp}.json"
    filepath = os.path.join(save_directory, filename)

    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(tree_data, f, indent=4, ensure_ascii=False)
        
    print(f"✅ Shadow Tree saved successfully at: {filepath}")


# ==========================================
# 4. EXECUTION START
# ==========================================
if __name__ == "__main__":
    
    # 🎯 DEFINE YOUR SAVE ADDRESS HERE:
    # Use 'r' before the string so Windows backslashes don't cause errors.
    CUSTOM_SAVE_PATH = r"C:\Users\Hp\OneDrive\Desktop\project7\shadow_tree.py"
    
    print("--- 🕷️ Advanced State-Diffing UI Crawler ---")
    print("Quickly focus the target window! Starting in 3 seconds...")
    time.sleep(3)

    target_window = auto.GetForegroundControl()
    
    # Check to make sure we actually grabbed a valid window
    if not target_window:
        print("❌ Error: Could not detect a foreground window. Please click on your app.")
        exit()

    master_tree = build_shadow_tree(target_window)
    
    clean_app_name = target_window.Name.replace(" ", "_").replace("*", "")
    if not clean_app_name:
        clean_app_name = "UnknownApp"
    
    # Pass the custom path to your save function
    save_tree_to_folder(master_tree, clean_app_name, CUSTOM_SAVE_PATH)