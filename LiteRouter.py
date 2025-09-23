import pyads
import threading
import asyncio
import socket
import select
import time
import os
import xml.etree.ElementTree as ET
import platform
from tkinter import messagebox, Tk
from tkinter import Toplevel, Frame, Text, Scrollbar, VERTICAL, RIGHT, Y, LEFT, BOTH



class TcpStateObject:
    def __init__(self):
        self.data = bytearray(1024)  # Buffer size, adjust as needed
        self.CurrentIndex = 0

class RouteManager:
    def __init__(self):
        self.AddRouteSuccess = False
        self.AddRouteError = False
        self._remoteAMSNetID = None
        self.ADSErrorCode = 0
        self.UDPSocket = None
        self.RouteAdded = False

    async def EZRegisterToRemote(self, local_name, local_ip, my_ams_net_id, username, password, remote_ip, use_static_route):

        my_ip_address = local_ip
        router_table_name = "TCP_" + local_name
        int_send_length = 27 + len(router_table_name) + 15 + len(username) + 5 + len(password) + 5 + len(my_ip_address) + 1

        if not use_static_route:
            int_send_length += 8

        sendbuf = bytearray(int_send_length + 1)

        sendbuf[0] = 3
        sendbuf[1] = 102
        sendbuf[2] = 20
        sendbuf[3] = 113
        sendbuf[4] = 0
        sendbuf[5] = 0
        sendbuf[6] = 0
        sendbuf[7] = 0
        sendbuf[8] = 6
        sendbuf[9] = 0
        sendbuf[10] = 0
        sendbuf[11] = 0

        # Copy AMS Net ID into the buffer at the correct position
        sendbuf[12:18] = my_ams_net_id

        sendbuf[18] = 16
        sendbuf[19] = 39

        if use_static_route:
            sendbuf[20] = 5
        else:
            sendbuf[20] = 6

        sendbuf[21] = 0
        sendbuf[22] = 0
        sendbuf[23] = 0
        sendbuf[24] = 12
        sendbuf[25] = 0
        sendbuf[26] = len(router_table_name) + 1
        sendbuf[27] = 0

        i = 28
        sendbuf[i:i + len(router_table_name)] = router_table_name.encode('ascii')
        i += len(router_table_name)

        sendbuf[i] = 0
        i += 1

        sendbuf[i] = 7
        sendbuf[i + 1] = 0
        sendbuf[i + 2] = 6
        sendbuf[i + 3] = 0
        i += 4

        # Copy AMS Net ID again into the buffer
        sendbuf[i:i + 6] = my_ams_net_id
        i += 6

        sendbuf[i] = 13
        sendbuf[i + 1] = 0
        i += 2

        sendbuf[i] = len(username) + 1
        sendbuf[i + 1] = 0
        i += 2

        sendbuf[i:i + len(username)] = username.encode('ascii')
        i += len(username)

        sendbuf[i] = 0
        i += 1

        sendbuf[i] = 2
        sendbuf[i + 1] = 0

        sendbuf[i + 2] = len(password) + 1
        sendbuf[i + 3] = 0
        i += 4

        sendbuf[i:i + len(password)] = password.encode('ascii')
        i += len(password)

        sendbuf[i] = 0
        i += 1

        sendbuf[i] = 5
        sendbuf[i + 1] = 0
        sendbuf[i + 2] = len(my_ip_address) + 1
        sendbuf[i + 3] = 0
        i += 4

        sendbuf[i:i + len(my_ip_address)] = my_ip_address.encode('ascii')
        i += len(my_ip_address)

        sendbuf[i] = 0
        i += 1

        if len(sendbuf) >= i + 8:
            sendbuf[i:i + 8] = struct.pack('BBBBBBBB', 9, 0, 4, 0, 1, 0, 0, 0)


        # Now create the UDP socket and send the message asynchronously
        address = (remote_ip, 48899)
        self.UDPSocket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.UDPSocket.settimeout(5.0)
        self.UDPSocket.setblocking(False)
        self.UDPSocket.connect(address)

        try:
            retries = 0
            state = TcpStateObject()
            c = 0
            timeout_occurred = False
            while retries < 2 and not self.AddRouteSuccess and not self.AddRouteError:
                self.UDPSocket.send(sendbuf)
                print(f"Message sent to {remote_ip}. Polling for response... (Attempt {retries + 1})")

                while not self.AddRouteSuccess and not self.AddRouteError and c < 80:
                    readable, _, _ = select.select([self.UDPSocket], [], [], 2.0)
                    if readable:
                        await self.DataReceivedA(self.UDPSocket, state)
                    else:
                        print(f"Timeout while waiting for data from {remote_ip}")
                        timeout_occurred = True
                        break

                    c += 1

                retries += 1

            if self.AddRouteSuccess:
                self.RouteAdded = True
                print(f"Route added successfully for PLC at {remote_ip}")
            elif timeout_occurred:
                self.RouteAdded = False
                print(f"Route was not added for {remote_ip} due to timeout.")
            elif self.AddRouteError:
                self.RouteAdded = False
                print("Error encountered while adding route.")
            else:
                self.RouteAdded = False
                print(f"Failed to add route for {remote_ip} due to select timeout.")

        finally:
            self.UDPSocket.close()

    async def DataReceivedA(self, udp_socket, state_obj):
        try:
            # Receive UDP message, block call, wait for data 
            bytes_received = udp_socket.recv(len(state_obj.data) - state_obj.CurrentIndex)

            # Update buffer
            state_obj.CurrentIndex += len(bytes_received)
            state_obj.data[state_obj.CurrentIndex:state_obj.CurrentIndex + len(bytes_received)] = bytes_received

            if state_obj.CurrentIndex > 31:
                AMSNetID = f"{state_obj.data[12]}.{state_obj.data[13]}.{state_obj.data[14]}.{state_obj.data[15]}.{state_obj.data[16]}.{state_obj.data[17]}"
                self._remoteAMSNetID = AMSNetID
                self.ADSErrorCode = state_obj.data[28] + state_obj.data[29] * 256

                if state_obj.data[27] == 0 and state_obj.data[28] == 0 and state_obj.data[29] == 0 and state_obj.data[30] == 0:
                    self.AddRouteSuccess = True
                else:
                    self.AddRouteError = True
                    self._remoteAMSNetID = "(null AMSID)"
                    print("Route addition failed. Error in response.")
                udp_socket.close()

            else:
                # Continue receiving asynchronously until enough data is received
                await self.DataReceivedA(udp_socket, state_obj)

        except socket.timeout:
            print("Socket timed out waiting for a response")
        
        except BlockingIOError:
            print("No data available right now, try again later")

        except Exception as e:
            print(f"Error receiving data: {e}")
            return
            
            
def extract_routes(file_path):
    import xml.etree.ElementTree as ET
    tree = ET.parse(file_path)
    root = tree.getroot()

    routes = []
    for route in root.find("RemoteConnections").findall("Route"):
        name = route.findtext("Name")
        address = route.findtext("Address")
        netid = route.findtext("NetId")
        type_ = True if route.findtext('Flags') is not None else False

        routes.append((name, address, netid, type_))
    return routes
    

def get_local_ams_netid():
    ams_net_id=None
    try:
        pyads.open_port()
        ams_net_id = pyads.get_local_address().netid
    except Exception as e:
        print(f"Unexpected error: {e} \nCheck if TwinCAT on local machine is running")
    finally:
        pyads.close_port()

    return ams_net_id
    
def string_to_byte_format(ip_string):
    # Split the string by the dot '.'
    parts = ip_string.split('.')
    
    # Convert each part to an integer and then to a byte
    byte_representation = bytes(int(part) for part in parts)
    
    return byte_representation
    
    
def test_connection(ams_net_id, port, name):
    plc = pyads.Connection(ams_net_id, port)
    try:
        # Open the connection
        plc.open()
        state = plc.read_state()
        #print(f"PLC Status: {state}")

        # Check if the PLC is in RUN state (state[0] == 5)
        if state[0] == 5:
            print(f"Connection to {name} established successfully.")
            return True
        else:
            print(f"{name} is not in RUN state.")
            return False

    except pyads.ADSError as ads_error:
        print(f"ADS Error: {ads_error}")
        # messagebox.showerror('Error', f"ADS Error: {ads_error} Unable to connect to {name}")
        return False
    except Exception as e:
        print(f"Unexpected Exception: {e}")
        # messagebox.showerror('Error', f"Unexpected Exception: {e} Unable to connect to {name}")
        return False
    finally:
        # Ensure the connection is closed if it was successfully opened
        if plc.is_open:
            plc.close()
        time.sleep(0.5)
        
def create_and_retest_route(entry, username, password, local_ams_net_id, system_name):
    name, remote_ip, ams_net_id, type_ = entry

    local_net_id = local_ams_net_id.split('.')
    local_netid_ip = '.'.join(local_net_id[:4])
    ams_net_id_bit = string_to_byte_format(local_ams_net_id)

    port = 851 if type_ else 801

    try:
        # Create route using the route manager
        route_manager = RouteManager()
        asyncio.run(route_manager.EZRegisterToRemote(system_name, local_netid_ip, ams_net_id_bit, username, password, remote_ip, use_static_route=True))

        if route_manager.AddRouteSuccess:
            # After route creation, retest the connection
            connection_ok = test_connection(ams_net_id, port, name)

        else:
            # Log is route was not successfully added
            raise Exception(f"Route was not added for {remote_ip}")

    except Exception as e:
        print(f"Error during route creation or testing for {name}: {e}")
        # Add the failed route to the failed_routes list
        with route_creation_lock:
            #failed_routes.append(f"{name} - {remote_ip} (Reason: {e})")
            failed_routes.append(f"{name} - {remote_ip}")
    
    finally:
        # Decrement the active route creation threads counter
        with route_creation_lock:
            global active_route_creation_threads
            active_route_creation_threads -= 1
            if active_route_creation_threads == 0:
                main_root.after(0, log_failed_routes)
                
                
def log_failed_routes():
    if failed_routes:
        failed_message = "Failed to create the following routes:\n\n" + "\n".join(failed_routes)

        # Ensure we have a root window for messagebox
        messagebox.showerror("Route Creation Failed", failed_message, parent=main_root)
                
    

route_creation_lock = threading.Lock()  # Lock for route creation threads
active_route_creation_threads = 0       # Counter for active route creation threads
lock = threading.Lock()                 # Lock for testing routes
failed_routes = []      
        
        
routes = extract_routes(r'C:\TwinCAT\3.1\Target\StaticRoutes.xml')

username = 'Administrator'
password = '1'
local_ams_net_id = get_local_ams_netid()
system_name = platform.node()

main_root = Tk()
main_root.withdraw()

threads = []
for route in routes:
    t = threading.Thread(
        target=create_and_retest_route,
        args=(route, username, password, local_ams_net_id, system_name)
    )
    t.start()
    threads.append(t)

# Wait for all threads to complete
for t in threads:
    t.join()


if failed_routes:
    failed_message = "Failed to create the following routes:\n\n" + "\n".join(failed_routes)
    messagebox.showerror("Route Creation Failed", failed_message, parent=main_root)    
