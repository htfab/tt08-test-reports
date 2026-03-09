#!/usr/bin/env python3

import random
import rp2

from ttboard.boot.demoboard_detect import DemoboardDetect
from ttboard.demoboard import DemoBoard

import gc
gc.threshold(10000)

DemoboardDetect.probe()

tt = DemoBoard()

# Select project
tt.shuttle.tt_um_rom_test.enable()

# Switch CPU clock to 200 MHz
machine.freq(200_000_000)

# ROM reference content
ROM_REF = [
	0xf4, 0x33, 0xaa, 0x13, 0x0a, 0x96, 0xb4, 0x56, 0x5c, 0x65, 0xb8, 0x3e, 0x53, 0x41, 0x2f, 0x8c,
	0x01, 0x09, 0x25, 0xd0, 0xa4, 0xcb, 0xd4, 0xd8, 0xb3, 0x15, 0xc1, 0xf3, 0x62, 0x04, 0x60, 0x02,
	0xa5, 0xed, 0x3a, 0x84, 0x14, 0xc4, 0x0f, 0x16, 0x1a, 0x05, 0xe4, 0x9a, 0x1f, 0x45, 0x1a, 0xac,
	0xa3, 0xf2, 0x92, 0x23, 0xa6, 0x2f, 0x59, 0xfb, 0x62, 0xab, 0xd5, 0x7f, 0x30, 0x15, 0x40, 0xdb,
]

# PIO Programs
@rp2.asm_pio(
	out_init = tuple(rp2.PIO.OUT_LOW for i in range(12)),
	set_init = (rp2.PIO.OUT_HIGH,),
	out_shiftdir = rp2.PIO.SHIFT_RIGHT,
	autopull = False,
	autopush = True, push_thresh = 12
)
def prog_read_pc_fast():
	# Setup
	pull()
	out(pindirs, 12)

	# Begin of main loop
	wrap_target()

	# Clear the word lines
	mov(osr, null)
	out(pins, 12)

	# Get the data to activate
	pull()

	# Pre-charge bit lines (enable / disable)
	set(pins, 0)
	set(pins, 1)

	# Enable wordline
	out(pins, 12)[4]
		# Need a delay of 4 above because with all the pipelining
		# the following in_ instructon will get data from a while
		# ago ... and so need delay to account for that

	# Read the block containing all input pins
	in_(pins, 12)

	# Clear the word lines
	mov(osr, null)
	out(pins, 12)

	# Loop
	wrap()

@rp2.asm_pio(
	out_init = tuple(rp2.PIO.OUT_LOW for i in range(12)),
	set_init = (rp2.PIO.OUT_HIGH,),
	out_shiftdir = rp2.PIO.SHIFT_RIGHT,
	autopull = False,
	autopush = True, push_thresh = 12
)
def prog_read_pc_safe():
	# Setup
	pull()
	out(pindirs, 12)

	# Begin of main loop
	wrap_target()

	# Clear the word lines
	mov(osr, null)
	out(pins, 12)

	# Get the data to activate
	pull()

	# Pre-charge bit lines (enable / disable)
	set(pins, 0)[8]
	set(pins, 1)

	# Read data to make sure pre-charge worked
	in_(pins, 12)

	# Enable wordline
	out(pins, 12)[8]

	# Read the block containing all input pins
	in_(pins, 12)

	# Clear the word lines
	mov(osr, null)
	out(pins, 12)

	# Loop
	wrap()

@rp2.asm_pio(
	out_init = tuple(rp2.PIO.OUT_LOW for i in range(12)),
	set_init = (rp2.PIO.OUT_HIGH,),
	out_shiftdir = rp2.PIO.SHIFT_RIGHT,
	autopull = False,
	autopush = True, push_thresh = 12
)
def prog_read_pu():
	# Setup
	pull()
	out(pindirs, 12)

	# Disable pre-charge bit
	set(pins, 1)

	# Begin of main loop
	wrap_target()

	# Get the data to activate
	pull()

	# Enable wordline
	out(pins, 12)[31]

	# Read the block containing all input pins
	in_(pins, 12)

	# Loop
	wrap()


# Class to use PIO to shift data
class PIOReadROM:

	def __init__(self, sm_id=0, freq=10_000_000):

		# State machine
		self.sm = rp2.StateMachine(sm_id)
		self.freq = freq

		# Current mode
		self.mode = None

	def read_pc_fast(self, addr):

		# Mode
		if self.mode != 'pc_fast':
			self.sm.active(0)
			self.sm.init(
				prog_read_pc_fast,
				freq = self.freq,
				in_base  = tt.pins.pin_uo_out0,
				out_base = tt.pins.pin_ui_in0,
				set_base = tt.pins.pin_uio7,
			)
			self.sm.active(1)
			self.sm.put(0xf0f)
			self.mode = 'pc_fast'

		# Set bitline muxing
		b = 0
		b |= (0x01 << (addr & 1))           # Bit Line Select
		b |= (0x04 << ((addr & 2) != 0))    # Mux[0]
		b |= (0x10 << ((addr & 4) != 0))    # Mux[1]
		b |= (1 << 6) | (1 << 7)

		tt.uio_oe_pico.set(0xff)
		tt.uio_in.set(b)

		# Word line
		addr >>= 3
		if addr >=4:
			addr += 4
		w = 1 << addr

		# Send word line to execute read
		self.sm.put(w)

		# Get value back
		v = self.sm.get()
		return ((v & 0xf00) >> 4) | (v & 0xf)

	def read_pc_safe(self, addr):

		# Mode
		if self.mode != 'pc_safe':
			self.sm.active(0)
			self.sm.init(
				prog_read_pc_safe,
				freq = self.freq,
				in_base  = tt.pins.pin_uo_out0,
				out_base = tt.pins.pin_ui_in0,
				set_base = tt.pins.pin_uio7,
			)
			self.sm.active(1)
			self.sm.put(0xf0f)
			self.mode = 'pc_safe'

		# Set bitline muxing
		b = 0
		b |= (0x01 << (addr & 1))           # Bit Line Select
		b |= (0x04 << ((addr & 2) != 0))    # Mux[0]
		b |= (0x10 << ((addr & 4) != 0))    # Mux[1]
		b |= (1 << 6) | (1 << 7)

		tt.uio_oe_pico.set(0xff)
		tt.uio_in.set(b)

		# Word line
		addr >>= 3
		if addr >=4:
			addr += 4
		w = 1 << addr

		# Send word line to execute read
		self.sm.put(w)

		# Get values back
		v1 = self.sm.get()
		v2 = self.sm.get()

		if v1 != 0x00:
			return -1

		return ((v2 & 0xf00) >> 4) | (v2 & 0xf)

	def read_pu(self, addr):

		# Mode
		if self.mode != 'pu':
			self.sm.active(0)
			self.sm.init(
				prog_read_pu,
				freq = self.freq,
				in_base  = tt.pins.pin_uo_out0,
				out_base = tt.pins.pin_ui_in0,
				set_base = tt.pins.pin_uio7,
			)
			self.sm.active(1)
			self.sm.put(0xf0f)
			self.mode = 'pu'

		# Set bitline muxing and enable pull-up
		b = 0
		b |= (0x01 << (addr & 1))           # Bit Line Select
		b |= (0x04 << ((addr & 2) != 0))    # Mux[0]
		b |= (0x10 << ((addr & 4) != 0))    # Mux[1]
		b |= (0 << 6) | (1 << 7)

		tt.uio_oe_pico.set(0xff)
		tt.uio_in.set(b)

		# Word line
		addr >>= 3
		if addr >=4:
			addr += 4
		w = 1 << addr

		# Send word line to execute read
		self.sm.put(w)

		# Get values back
		v = self.sm.get()
		return ((v & 0xf00) >> 4) | (v & 0xf)


# Shuffling
def shuffle(array):
	for i in range(len(array)-1, 0, -1):
		j = random.randrange(i+1)
		array[i], array[j] = array[j], array[i]
	return array

# Validation
def validate(name, data):
	err = 0

	if data != ROM_REF:
		print(f"{name} read failed")
		for i in range(64):
			if data[i] != ROM_REF[i]:
				err += 1
				print(f"@{i:02x} {data[i]:02x} != {ROM_REF[i]:02x}")
	else:
		print(f"{name} read OK !")

	return err


# Create PIO access
pio = PIOReadROM(freq=100_000_000)

# Infinite loop
loop = 0
err  = [ 0, 0, 0 ]

while True:
	# Info
	print(f"--- Loop {loop} (Total error so far {err[0]} / {err[1]} / {err[2]})")
	loop += 1

	# Pick a randomized read order
	seq = shuffle(list(range(64)))

	# Run pull-up reads
	rom_pu = [0] * 64
	for addr in seq:
		rom_pu[addr] = pio.read_pu(addr)

	err[0] += validate("Pull-up", rom_pu)

	# Run precharge safe reads
	rom_pc_safe = [0] * 64
	for addr in seq:
		rom_pc_safe[addr] = pio.read_pc_safe(addr)

	err[1] += validate("Prechage safe", rom_pc_safe)

	# Run precharge fast reads
	rom_pc_fast = [0] * 64
	for addr in seq:
		rom_pc_fast[addr] = pio.read_pc_fast(addr)

	err[2] += validate("Prechage fast", rom_pc_fast)

