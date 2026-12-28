r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


EncoderControlMixin — Encoder power, reset, and mode selection.

Author:
    LENZ ENCODERS, 2020-2026
'''


import time
import logging
from typing import Dict, Literal, Iterable
from ..biss import BiSSBank
from .uart import UartCmd
from .errors import FlashToolError
from .hex_utils import generate_hex_line

logger = logging.getLogger(__name__)


RESOLUTION_MAP: Dict[int, str] = {
    0: "17-bit", 1: "18-bit", 2: "19-bit", 3: "20-bit",
    4: "21-bit", 5: "22-bit", 6: "23-bit", 7: "24-bit",
}
"""REV_RES HystRes field (bits 27:25) code → resolution label. Used by
``FlashTool.set_resolution_and_direction`` and the CLI register-dump decoder."""


_BITS_TO_HYST_RES: Dict[int, int] = {
    17: 0, 18: 1, 19: 2, 20: 3, 21: 4, 22: 5, 23: 6, 24: 7,
}


class EncoderControlMixin:
    """Mixin providing encoder power control, FlashTool reset, and mode/channel selection."""

    def set_resolution_and_direction(
        self,
        bits: int = 24,
        direction: Literal["CW", "CCW"] = "CW",
    ) -> None:
        """
        Configures encoder resolution and rotation direction, persists to flash, and power-cycles.

        Writes the REV_RES register (``BiSSBank.REV_RES_REG_INDEX``, 0x54) with the
        requested HystRes / CvCfg combination, keeps the stored zero offset, and runs the full
        ``read → unlocksetup → unlockflash → write → saveflash → power_cycle`` sequence
        so the new configuration is active on return.

        Register layout (32-bit word):
            bits 31:28 — reserved (0)
            bits 27:25 — HystRes (resolution code)
            bit  24    — CvCfg: 0 = CW-increasing, 1 = CCW-increasing
            bits 23:0  — OutDif, the zero offset (kept as it is)

        Args:
            bits: Resolution in bits. Accepted: 17, 18, 19, 20, 21, 22, 23, 24. Defaults to 24.
            direction: "CW" (default) or "CCW".

        Raises:
            ValueError: If ``bits`` or ``direction`` is outside the supported set.

        Example:
            >>> ft.set_resolution_and_direction()                # 24-bit, CW (defaults)
            >>> ft.set_resolution_and_direction(bits=22)         # 22-bit, CW
            >>> ft.set_resolution_and_direction(24, "CCW")       # 24-bit, CCW
        """
        if bits not in _BITS_TO_HYST_RES:
            raise ValueError(
                f"Unsupported resolution: {bits}. "
                f"Supported: {sorted(_BITS_TO_HYST_RES)} bits."
            )
        if direction not in ("CW", "CCW"):
            raise ValueError(f'Direction must be "CW" or "CCW", got {direction!r}')

        hyst_res = _BITS_TO_HYST_RES[bits]
        cv_cfg = 0 if direction == "CW" else 1
        current = int.from_bytes(bytes(self.biss_addr_read(BiSSBank.REV_RES_REG_INDEX, 4)), 'little')
        zero_offset = current & 0xFFFFFF
        value = (hyst_res << 25) | (cv_cfg << 24) | zero_offset

        logger.info(
            "Setting encoder: %d-bit %s (REV_RES = 0x%08X)",
            bits, direction, value,
        )

        self.biss_write_command('unlocksetup')
        self.biss_write_command('unlockflash')
        # Always 4 bytes: a plain int would be shortened if its value is small
        self.biss_write_word(BiSSBank.REV_RES_REG_INDEX, bytearray(value.to_bytes(4, 'little')))
        self.biss_write_command('saveflash')
        time.sleep(0.2)
        self.encoder_power_cycle()

    def encoder_power_off(self) -> None:
        """
        Powers off the encoder on channel 2.

        Sends a POWER_OFF command to the BiSS encoder connected to channel 2 of the FlashTool device.

        Returns:
            None

        Example:
            >>> ft = FlashTool()
            >>> ft.encoder_power_off()
        """
        logger.debug('Sending POWER_OFF command to the encoder')
        tx_row = bytes.fromhex(generate_hex_line(0, UartCmd.CMD_POWER_OFF, [0])[1:])
        self._write_to_port(tx_row)

    def encoder_power_on(self) -> None:
        """
        Powers on the encoder on channel 2.

        Sends a POWER_ON command to the BiSS encoder connected to channel 2 of the FlashTool device.

        Returns:
            None

        Example:
            >>> ft = FlashTool()
            >>> ft.encoder_power_on()
        """
        logger.debug('Sending POWER_ON command to the encoder')
        tx_row = bytes.fromhex(generate_hex_line(0, UartCmd.CMD_POWER_ON, [0])[1:])
        self._write_to_port(tx_row)

    def encoder_ch1_power_off(self) -> None:
        """
        Powers off the encoder on channel 1.

        Sends a POWER_OFF command to the BiSS encoder connected to channel 1 of the FlashTool device.

        Returns:
            None

        Example:
            >>> ft = FlashTool()
            >>> ft.encoder_ch1_power_off()
        """
        logger.debug('Sending POWER_OFF command to the encoder')
        tx_row = bytes.fromhex(generate_hex_line(0, UartCmd.CMD_CH1_POWER_OFF, [0])[1:])
        self._write_to_port(tx_row)

    def encoder_ch1_power_on(self) -> None:
        """
        Powers on the encoder on channel 1.

        Sends a POWER_ON command to the BiSS encoder connected to channel 1 of the FlashTool device.

        Returns:
            None

        Example:
            >>> ft = FlashTool()
            >>> ft.encoder_ch1_power_on()
        """
        logger.debug('Sending POWER_ON command to the encoder')
        tx_row = bytes.fromhex(generate_hex_line(0, UartCmd.CMD_CH1_POWER_ON, [0])[1:])
        logger.debug(tx_row.hex())
        self._write_to_port(tx_row)

    def encoder_power_cycle(self) -> None:
        """
        Performs a power cycle on the encoder on channel 2.

        Powers off the encoder, waits 0.1 seconds, powers it back on, and waits another 0.1 seconds to ensure stabilization.

        Returns:
            None

        Example:
            >>> ft = FlashTool()
            >>> ft.encoder_power_cycle()
        """
        self.encoder_power_off()
        time.sleep(0.1)
        self.encoder_power_on()
        time.sleep(0.1)
        logger.debug('Performed power cycle to the encoder.')

    def encoder_ch1_power_cycle(self) -> None:
        """
        Performs a power cycle on the encoder on channel 1.

        Powers off the encoder, waits 0.1 seconds, powers it back on, and waits another 0.1 seconds to ensure stabilization.

        Returns:
            None

        Example:
            >>> ft = FlashTool()
            >>> ft.encoder_ch1_power_cycle()
        """
        self.encoder_ch1_power_off()
        time.sleep(0.1)
        self.encoder_ch1_power_on()
        time.sleep(0.1)
        logger.debug('Performed power cycle to the encoder.')

    def flashtool_rst(self) -> None:
        """
        Resets the FlashTool device.

        Sends a RESET command to the FlashTool, reinitializing its internal state.

        Returns:
            None

        Example:
            >>> ft = FlashTool()
            >>> ft.flashtool_rst()
        """
        logger.info('Sending RESET command to FlashTool')
        tx_row = bytes.fromhex(generate_hex_line(0, UartCmd.CMD_NVRST, [0])[1:])
        self._write_to_port(tx_row)
        time.sleep(0.01)

    def select_spi_channel(self, channel: Literal["channel1", "channel2"]) -> None:
        """
        Select SPI communication channel.

        Sends a SELECT CHANNEL command to the FlashTool.

        There are two channels:
            channel1;
            channel2.

        Args:
            channel: "channel1" or "channel2".

        Returns:
            None

        Raises:
            ValueError: If the mode is not channel1 or channel2.

        Example:
            >>> ft = FlashTool()
            >>> ft.select_SPI_channel('channel1')
        """
        channel_mapping = {
            "channel1": (0, "CHANNEL 1"),
            "channel2": (1, "CHANNEL 2")
        }

        if channel not in channel_mapping:
            raise ValueError(f'Invalid channel: "{channel}". Must be "channel1" or "channel2".')

        channel_num, channel_desc = channel_mapping[channel]
        logger.info(f"Selected Channel: {channel_num} - {channel_desc}")

        tx_row = bytes.fromhex(generate_hex_line(0, UartCmd.CMD_SELECT_SPI_CH, [channel_num])[1:])
        self._port.reset_output_buffer()
        self._port.write(tx_row)
        self._port.flush()

    def select_flashtool_mode(self, mode: Literal["spi_spi", "ab_uart", "spi_uart_irs", "ab_spi", "default_spi"]) -> None:
        """
        Select FlashTool communication mode.

        Sends a SELECT FLASHTOOL MODE command to configure the communication protocol
        for both channels of the FlashTool.

        Available modes:
            "spi_spi"      - Channel 1: SPI, Channel 2: SPI
            "ab_uart"      - Channel 1: AB signal, Channel 2: UART
            "spi_uart_irs" - Channel 1: SPI, Channel 2: UART for IRS encoders
            "ab_spi"       - Channel 1: AB signal, Channel 2: SPI
            "default_spi"  - Default mode: Channel 1: None, Channel 2: SPI

        Args:
            mode: Communication mode as descriptive string:
                - "spi_spi"      (0: BISS_MODE_SPI_SPI)
                - "ab_uart"      (1: BISS_MODE_AB_UART)
                - "spi_uart_irs" (2: BISS_MODE_SPI_UART_IRS)
                - "ab_spi"       (3: BISS_MODE_AB_SPI)
                - "default_spi"  (4: BISS_MODE_DEFAULT_SPI)

        Returns:
            None

        Raises:
            ValueError: If invalid mode string provided

        Example:
            >>> ft = FlashTool()
            >>> ft.select_flashtool_mode("spi_spi")  # Sets SPI on both channels
            >>> ft.select_flashtool_mode("spi_uart_irs")  # Sets SPI + UART for IRS
        """
        mode_mapping = {
            "spi_spi": (0, "BISS_MODE_SPI_SPI"),
            "ab_uart": (1, "BISS_MODE_AB_UART"),
            "spi_uart_irs": (2, "BISS_MODE_SPI_UART_IRS"),
            "ab_spi": (3, "BISS_MODE_AB_SPI"),
            "default_spi": (4, "BISS_MODE_DEFAULT_SPI")
        }

        if mode not in mode_mapping:
            valid_modes = list(mode_mapping.keys())
            raise ValueError(f'Invalid mode: "{mode}". Must be one of: {valid_modes}')

        mode_num, mode_desc = mode_mapping[mode]
        logger.info(f"Selected FlashTool mode: {mode_num} - {mode_desc}")

        tx_row = bytes.fromhex(generate_hex_line(0, UartCmd.CMD_SELECT_FLASHTOOL_MODE, [mode_num])[1:])
        self._port.reset_output_buffer()
        self._port.write(tx_row)
        self._port.flush()
        time.sleep(0.05)

    def select_FlashTool_current_sensor_mode(self, mode: Literal["disable", "enable"]) -> None:
        """
        Select FlashTool Current sensor mode.

        Sends a SELECT Current sensor mode command to the FlashTool.

        Available modes:
            "disable" - CURRENT_SENSOR_MODE_DISABLE (0)
            "enable"  - CURRENT_SENSOR_MODE_ENABLE (1)

        Args:
            mode: Current sensor mode as descriptive string:
                - "disable" (0: CURRENT_SENSOR_MODE_DISABLE)
                - "enable"  (1: CURRENT_SENSOR_MODE_ENABLE)

        Returns:
            None

        Raises:
            ValueError: If invalid mode string provided

        Example:
            >>> ft = FlashTool()
            >>> ft.select_FlashTool_current_sensor_mode("disable")
            >>> ft.select_FlashTool_current_sensor_mode("enable")
        """
        mode_mapping = {
            "disable": (0, "CURRENT_SENSOR_MODE_DISABLE"),
            "enable": (1, "CURRENT_SENSOR_MODE_ENABLE")
        }

        if mode not in mode_mapping:
            valid_modes = list(mode_mapping.keys())
            raise ValueError(f'Invalid mode: "{mode}". Must be one of: {valid_modes}')

        mode_num, mode_desc = mode_mapping[mode]
        logger.info(f"Selected current sensor mode: {mode_num} - {mode_desc}")

        tx_row = bytes.fromhex(generate_hex_line(0, UartCmd.CMD_SELECT_FLASHTOOL_CURRENT_SENSOR_MODE, [mode_num])[1:])
        logger.debug(f"Current sensor mode command: {tx_row.hex()}")
        self._port.reset_output_buffer()
        self._port.write(tx_row)
        self._port.flush()

    def select_spi_ch1_mode(self, mode: Literal["lenz_biss", "lir_ssi", "lir_biss_21b"]) -> None:
        """
        Select SPI channel 1 mode.

        Sends a SELECT channel 1 SPI mode command to the FlashTool.

        Available modes:
            "lenz_biss"    - CH1_LENZ_BISS (0)
            "lir_ssi"      - CH1_LIR_SSI (1)
            "lir_biss_21b" - CH1_LIR_BISS_21B (2)

        Args:
            mode: SPI channel 1 mode as descriptive string:
                - "lenz_biss"    (0: CH1_LENZ_BISS)
                - "lir_ssi"      (1: CH1_LIR_SSI)
                - "lir_biss_21b" (2: CH1_LIR_BISS_21B)

        Returns:
            None

        Raises:
            ValueError: If invalid mode string provided

        Example:
            >>> ft = FlashTool()
            >>> ft.select_spi_ch1_mode("lenz_biss")
            >>> ft.select_spi_ch1_mode("lir_ssi")
        """
        mode_mapping = {
            "lenz_biss": (0, "CH1_LENZ_BISS"),
            "lir_ssi": (1, "CH1_LIR_SSI"),
            "lir_biss_21b": (2, "CH1_LIR_BISS_21B")
        }

        if mode not in mode_mapping:
            valid_modes = list(mode_mapping.keys())
            raise ValueError(f'Invalid mode: "{mode}". Must be one of: {valid_modes}')

        mode_num, mode_desc = mode_mapping[mode]
        logger.info(f"Selected SPI channel 1 Mode: {mode_num} - {mode_desc}")

        tx_row = bytes.fromhex(generate_hex_line(0, UartCmd.CMD_SELECT_CH1_MODE, [mode_num])[1:])
        self._port.reset_output_buffer()
        self._port.write(tx_row)
        self._port.flush()

    def select_rs485_address(self, address: Literal[
            "adr0", "adr1", "adr2", "adr3",
            "adr4", "adr5", "adr6", "adr7"
        ]) -> None:
        """
        Select RS485 encoder address.

        Sends a SELECT RS485 ADDRESS command to configure the RS485
        address used by the FlashTool in AB_UART mode.

        Available addresses:
            "adr0" - RS485_ADR0 (0)
            "adr1" - RS485_ADR1 (1)
            "adr2" - RS485_ADR2 (2)
            "adr3" - RS485_ADR3 (3)
            "adr4" - RS485_ADR4 (4)
            "adr5" - RS485_ADR5 (5)
            "adr6" - RS485_ADR6 (6)
            "adr7" - RS485_ADR7 (7)

        Args:
            address: RS485 address as descriptive string.

        Raises:
            ValueError: If invalid address provided.

        Example:
            >>> ft.select_rs485_address("adr2")
            >>> ft.select_rs485_address("adr5")
        """
        address_mapping = {
            "adr0": (0, "RS485_ADR0"),
            "adr1": (1, "RS485_ADR1"),
            "adr2": (2, "RS485_ADR2"),
            "adr3": (3, "RS485_ADR3"),
            "adr4": (4, "RS485_ADR4"),
            "adr5": (5, "RS485_ADR5"),
            "adr6": (6, "RS485_ADR6"),
            "adr7": (7, "RS485_ADR7"),
        }

        if address not in address_mapping:
            valid_addresses = list(address_mapping.keys())
            raise ValueError(
                f'Invalid RS485 address: "{address}". '
                f'Must be one of: {valid_addresses}'
            )

        address_num, address_desc = address_mapping[address]
        logger.info(f"Selected RS485 address: {address_num} - {address_desc}")

        tx_row = bytes.fromhex(generate_hex_line(0, UartCmd.CMD_SELECT_RS485_ADDRESS, [address_num])[1:])

        self._port.reset_output_buffer()
        self._port.write(tx_row)
        self._port.flush()

        self.rs485_address = address


    def detect_rs485_address(
        self,
        addresses: Iterable[str] = (
            "adr0", "adr1", "adr2", "adr3",
            "adr4", "adr5", "adr6", "adr7",
        ),
        retries: int = 2,
    ) -> str:
        """
        Automatically detect RS485 encoder address.

        Detection is performed by reading encoder information
        using biss_read_snum().

        Args:
            addresses: RS485 addresses to check.
            retries: Number of attempts for each address.

        Returns:
            str: Detected RS485 address.

        Raises:
            FlashToolError: If no encoder is detected.
            ValueError: If invalid addresses or retries are provided.
        """

        valid_addresses = {
            "adr0", "adr1", "adr2", "adr3",
            "adr4", "adr5", "adr6", "adr7",
        }

        addresses = tuple(addresses)

        if not addresses:
            raise ValueError("Address list cannot be empty")

        if any(address not in valid_addresses for address in addresses):
            raise ValueError(
                f"Invalid RS485 address. Available: {sorted(valid_addresses)}"
            )

        if retries < 1:
            raise ValueError("retries must be >= 1")

        previous_address = getattr(self, "rs485_address", None)

        logger.info("Starting RS485 address detection")

        for address in addresses:

            logger.debug("Checking RS485 address: %s", address)

            self.select_rs485_address(address)

            for attempt in range(1, retries + 1):

                logger.debug(
                    "Reading encoder information: %s, attempt %d/%d",
                    address,
                    attempt,
                    retries,
                )

                try:
                    encoder_data = self.biss_read_snum()

                    if encoder_data is None:
                        continue

                    bootloader, serial_number, mfg_date, program = encoder_data

                    if not serial_number:
                        continue

                    self.rs485_address = address

                    logger.info(
                        "RS485 encoder detected: %s, serial number: %s",
                        address,
                        serial_number,
                    )

                    return address

                except FlashToolError as exc:
                    logger.debug(
                        "RS485 address %s failed: %s",
                        address,
                        exc,
                    )

        if previous_address is not None:
            self.select_rs485_address(previous_address)

        raise FlashToolError(
            "RS485 encoder not detected. "
            "No valid encoder response received for addresses: "
            f"{addresses}"
        )