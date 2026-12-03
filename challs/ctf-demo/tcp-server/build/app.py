#!/usr/bin/python3 -u

import base64

if __name__ == '__main__':
    print(" _  _  ___  __    ___   ", flush=True)
    print("( \\/ )/ _ \\(  )  / _ \\  ", flush=True)
    print(" \\  /( (_) ))(__( (_) ) ", flush=True)
    print(" (__) \\___/(____)\\___/  \n", flush=True)
    print("Welcome to Y0L0 S3cr3t S3rv3r!\n", flush=True)
    print("\n", flush=True)
    print("Code format: Format [0-9]{4}\n", flush=True)
    
    secret = '1337'
    
    data = input("Enter leet code: ")
    data = data.rstrip()
    print("Analyzing code ["+data+"]")

    if data==secret:
        with open('flag.txt', 'rb') as f:
            data = f.read()
            base64_bytes = base64.b64encode(data)
            base64_message = base64_bytes.decode('ascii')
            print("Base64 encoded flag:\n", flush=True)
            print(base64_message, flush=True)
    else:
        print("Wrong code\n", flush=True)
    print("\nBye\n", flush=True)
    