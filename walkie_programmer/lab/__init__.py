"""Radio Lab: tools for radios no driver supports yet.

probe      - try every known handshake family and report what answers
trace      - read/write serial traces (ours and CHIRP's format), group into exchanges
proxy      - record the factory software's traffic through a virtual COM port pair
replay     - replay a recorded session to back up / restore a radio, assemble images
finder     - diff images, locate frequencies and tones, infer the channel layout
declarative- a driver defined by a JSON spec (replay protocol + field layout), no code
"""
