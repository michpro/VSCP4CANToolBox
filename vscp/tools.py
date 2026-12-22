"""
VSCP Tools Module.

This module provides high-level utilities for interacting with VSCP nodes.
It includes functionality for scanning the bus, managing node lists,
reading/writing registers (Extended Page Protocol), broadcasting time,
and performing firmware updates over CAN.

@file tools.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
# pylint: disable=too-many-lines


import time
import datetime
import asyncio
from typing import Callable
from crc import Calculator, Crc16
from gui.common import update_progress # pylint: disable=no-name-in-module
from . import message as _message_module
from .message import Message


MAX_CAN_DLC = 8
THIS_NODE_NICKNAME = 0
MAX_NICKNAME_ID = 254
PROBE_SLEEP = 0.001
PROBE_GAP_SHORT = 0.25
PROBE_GAP_LONG = 1.1
BLOCK_WRITE_GAP = 5.0
PROBE_RETRIES_SHORT = int(PROBE_GAP_SHORT / PROBE_SLEEP)
PROBE_RETRIES_LONG = int(PROBE_GAP_LONG / PROBE_SLEEP)
FIRMWARE_WRITE_ACK_CHECK_RETRIES = int(BLOCK_WRITE_GAP / PROBE_SLEEP)
FIRMWARE_BLOCK_WRITE_RETRIES = 5
FIRMWARE_CHUNK_WRITE_RETRIES = 5
FIRMWARE_FLASH_ERASED_VALUE = 0xFF


_message = Message()
_nodes: dict = {}
_async_work: bool = False
_this_nickname: int = THIS_NODE_NICKNAME
_node_id_observers: list = []


async def _wait_for_ack(arm_predicate, match_fn, retries: int):
    """Waits for an ACK frame with signaled wakeup (same budget as polling).

    Drain-first: the queue is scanned before arming and after every wakeup,
    so an ACK landing between drain and wait is never missed.

    Args:
        arm_predicate: Callable receiving a VSCP message dict; True wakes
            the waiter (same class + nickname check the loops use).
        match_fn: Callable receiving a matching message; True ends the
            wait. False frames are consumed and ignored, waiting continues.
        retries: Wait budget in PROBE_SLEEP units (same constant the
            polled loop used).

    Returns:
        The first message accepted by match_fn, or None on timeout.
    """
    result = None
    deadline = asyncio.get_running_loop().time() + retries * PROBE_SLEEP
    _message_module.arm_ack_wait(arm_predicate)
    try: # pylint: disable=too-many-nested-blocks
        while True:
            while _message.available() > 0:
                vscp_result = _message.pop_front()
                if vscp_result is not None and True is arm_predicate(vscp_result):
                    if True is match_fn(vscp_result):
                        result = vscp_result
                        break
            if result is not None:
                break
            remaining = deadline - asyncio.get_running_loop().time()
            if 0 >= remaining:
                break
            event = _message_module.ack_event()
            if event is None:
                await asyncio.sleep(min(PROBE_SLEEP, remaining))
            else:
                try:
                    await asyncio.wait_for(event.wait(), timeout=remaining)
                except asyncio.TimeoutError:
                    pass
                event.clear()
    finally:
        _message_module.arm_ack_wait(None)
    return result


def set_async_work(async_work: bool) -> None:
    """Toggles the async-work flag and the message feeder.

    Args:
        async_work: True if an asynchronous operation is active,
                           False otherwise.
    """
    global _async_work # pylint: disable=global-statement
    _async_work = async_work
    if async_work:
        _message.enable_feeder()
    else:
        _message.disable_feeder()


def is_async_work() -> bool:
    """True while an asynchronous operation is in progress."""
    return _async_work


def add_node_id_observer(observer: Callable[[int, int], None]) -> None:
    """Registers a node-ID change callback (old_id, new_id).

    Args:
        observer: A function that accepts (old_id, new_id).
    """
    if callable(observer):
        _node_id_observers.append(observer)


def _notify_node_id_observers(old_id: int, new_id: int) -> None:
    """
    Notifies all registered observers of a node ID change.

    Args:
        old_id: The previous node ID.
        new_id: The updated node ID.
    """
    for observer in _node_id_observers:
        observer(old_id, new_id)


def guid_str(guid: list) -> str:
    """
    Converts a GUID list of integers to a colon-separated string.

    Args:
        guid: List of 16 byte values.

    Returns:
        str: String representation (e.g., "FF:00:...")
    """
    return ":".join(f"{val:02X}" for val in guid)


def set_this_node_nickname(nickname: int):
    """
    Sets the nickname for the host/controller node.

    Args:
        nickname: The nickname ID (0-254).
    """
    global _this_nickname # pylint: disable=global-statement
    _this_nickname = max(min(254, nickname), 0)


def get_this_node_nickname() -> int:
    """
    Gets the current nickname of the host/controller node.

    Returns:
        int: The nickname ID.
    """
    return _this_nickname


def is_node_on_list(nickname: int) -> bool:
    """
    Checks if a node with the given nickname exists in the internal node list.

    Args:
        nickname: The nickname to check.

    Returns:
        bool: True if found, False otherwise.
    """
    return nickname in _nodes


def append_node(node: dict) -> None:
    """Adds or updates a node, stamping it with the current monotonic time.

    Args:
        node: Node record; requires 'id', 'last_seen' is preserved if set.
    """
    if 'id' in node:
        if 'last_seen' not in node:
            node['last_seen'] = time.monotonic()
        _nodes[node['id']] = node


def touch_node(nickname: int) -> None:
    """Refreshes the last-seen stamp of a known node.

    Args:
        nickname: Nickname of the node seen on the bus.
    """
    if nickname in _nodes:
        _nodes[nickname]['last_seen'] = time.monotonic()


def remove_node(nickname: int) -> bool:
    """Removes a single node.

    Args:
        nickname: Nickname of the node to drop.

    Returns:
        bool: True when a node was removed, False when unknown.
    """
    if nickname in _nodes:
        del _nodes[nickname]
        return True
    return False


def update_node_id(old_id: int, new_id: int) -> None:
    """
    Updates the ID of an existing node.

    Notifies registered observers about the change.

    Args:
        old_id: The current node ID.
        new_id: The new node ID.
    """
    if old_id in _nodes:
        node_data = _nodes.pop(old_id)
        node_data['id'] = new_id
        _nodes[new_id] = node_data
        _notify_node_id_observers(old_id, new_id)


def get_nodes() -> list:
    """
    Retrieves the list of discovered nodes.

    Returns a sorted list to maintain compatibility with UI iteration.
    """
    return sorted(list(_nodes.values()), key=lambda x: x['id'])


def clear_nodes() -> None:
    """Clears the internal storage of discovered nodes."""
    _nodes.clear()


def send_vscp_event(priority_name: str, class_name: str, type_name: str, data: list, nickname: int | None = None) -> None: # pylint: disable=line-too-long
    """
    Constructs and sends an arbitrary VSCP event to the bus.

    Args:
        priority_name: VSCP Priority (e.g., 'Normal low', 'Highest').
        class_name: The VSCP Class name.
        type_name: The VSCP Type name.
        data: The list of raw payload bytes.
        nickname: Custom origin node ID. Defaults to the host controller's nickname.
    """
    vscp_msg = {
        'class':        {'id': None,    'name': class_name},
        'type':         {'id': None,    'name': type_name},
        'priority':     {'id': None,    'name': priority_name},
        'nickName':     nickname if nickname is not None else _this_nickname,
        'isHardCoded':  False,
        'data':         data
    }
    _message.send(vscp_msg)


async def probe_node(nickname: int):
    """
    Probes a specific nickname to check if a node is present.

    Sends a NEW_NODE_ONLINE message and waits for a PROBE_ACK.

    Args:
        nickname: The nickname to probe.

    Returns:
        int or None: The confirmed nickname if found, otherwise None.
    """
    global _async_work # pylint: disable=global-statement
    has_parent = _async_work
    progress = 0.0
    step = 0.5 / PROBE_RETRIES_SHORT
    if _async_work is False:
        _async_work = True
        _message.enable_feeder()
        update_progress(0.0)
    result = None
    vscp_msg = {
        'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
        'type':         {'id': None,    'name': 'NEW_NODE_ONLINE'},
        'priority':     {'id': None,    'name': 'Lower'},
        'nickName':     _this_nickname,
        'isHardCoded':  False,
        'data':         [nickname]
        }
    _message.send(vscp_msg)
    if not has_parent:
        progress = 0.5
        update_progress(progress)
    for _ in range(PROBE_RETRIES_SHORT):
        check = False
        await asyncio.sleep(PROBE_SLEEP)
        while _message.available() > 0:
            vscp_result = _message.pop_front()
            if vscp_result is not None:
                check = (   (vscp_result['class']['name'] == vscp_msg['class']['name'])
                        and (vscp_result['type']['name'] == 'PROBE_ACK')
                        )
                if check is True:
                    result = vscp_result['nickName']
                    _message.flush()
                    break
        if not has_parent:
            progress = progress + step
            update_progress(progress)
        if check is True:
            break
    if not has_parent:
        _async_work = False
        _message.disable_feeder(True)
        update_progress(1.0)
    return result


async def get_node_info(nickname: int) -> dict: # pylint: disable=too-many-branches, too-many-locals, too-many-statements
    """
    Retrieves detailed information (GUID, MDF) from a node.

    Sends WHO_IS_THERE and collects multi-part responses.

    Args:
        nickname: The nickname of the target node.

    Returns:
        dict: A dictionary containing 'id', 'isHardCoded', 'guid', and 'mdf'.
              Returns empty dict if retrieval fails.
    """
    global _async_work # pylint: disable=global-statement
    has_parent = _async_work
    progress = 0.0
    step = 0.5 / PROBE_RETRIES_SHORT
    if _async_work is False:
        _async_work = True
        _message.enable_feeder()
        update_progress(0.0)
    vscp_msg = {
        'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
        'type':         {'id': None,    'name': 'WHO_IS_THERE'},
        'priority':     {'id': None,    'name': 'Lower'},
        'nickName':     _this_nickname,
        'isHardCoded':  False,
        'data':         [nickname]
        }
    _message.send(vscp_msg)
    if not has_parent:
        progress = 0.5
        update_progress(progress)
    max_response_messages = 7
    temp_result = {}
    guid = []
    mdf = []
    all_data_received = False
    is_hardcoded = False
    for _ in range(PROBE_RETRIES_LONG):
        await asyncio.sleep(PROBE_SLEEP)
        while _message.available() > 0:
            vscp_result = _message.pop_front()
            if vscp_result is not None:
                check = (   (vscp_result['class']['name'] == vscp_msg['class']['name'])
                        and (vscp_result['type']['name'] == 'WHO_IS_THERE_RESPONSE')
                        and (vscp_result['nickName'] == nickname)
                        )
                if check is True:
                    is_hardcoded = vscp_result['isHardCoded']
                    try:
                        temp_result[int(vscp_result['data'][0])] = vscp_result['data'][1:]
                    except (ValueError, TypeError):
                        pass
                    all_data_received = len(temp_result) == max_response_messages
            if all_data_received is True:
                break
        if not has_parent:
            progress = progress + step
            update_progress(progress)
        if all_data_received is True:
            break
    if all_data_received is True:
        result = []
        for idx in range(max_response_messages):
            result += temp_result[idx]
        guid = result[:16]
        mdf = result[16:]
        try:
            endpoint_idx = mdf.index(0)
        except ValueError:
            endpoint_idx = len(mdf)
        mdf = bytes(mdf[:endpoint_idx]).decode()
    if not has_parent:
        _async_work = False
        _message.disable_feeder(True)
        update_progress(1.0)
    return {'id': nickname, 'isHardCoded': is_hardcoded, 'guid': {'val': guid, 'str': guid_str(guid)}, 'mdf': mdf} if all_data_received else {} # pylint: disable=line-too-long


async def scan(min_node_id: int = 0, max_node_id: int = MAX_NICKNAME_ID) -> int:
    """
    Scans the bus for active nodes within a specified range.

    Updates the internal dictionary store.

    Args:
        min_node_id: Start of range (inclusive). Defaults to 0.
        max_node_id: End of range (inclusive). Defaults to 254.

    Returns:
        int: The number of nodes found.
    """
    global _async_work # pylint: disable=global-statement
    progress = 0.0
    update_progress(progress)
    result = -1
    if _async_work is False:
        _async_work = True
        _message.enable_feeder()
        _nodes.clear()
        min_node_id = max(min_node_id, 0)
        if max_node_id < min_node_id:
            max_node_id = min_node_id + 1
        max_node_id = min(max_node_id, MAX_NICKNAME_ID)
        step = 0.5 / (max_node_id - min_node_id + 1)

        for idx in range(min_node_id, max_node_id + 1):
            if idx is not _this_nickname:
                nickname = await probe_node(idx)
                if nickname is not None and nickname not in _nodes:
                    _nodes[nickname] = {'id': nickname}
            progress = progress + step
            update_progress(progress)

        result = len(_nodes)
        if result > 0:
            step = 0.5 / result
            current_ids = list(_nodes.keys())
            for node_id in current_ids:
                info = await get_node_info(node_id)
                if info:
                    _nodes[node_id] = info
                progress = progress + step
                update_progress(progress)

        _message.disable_feeder(True)
        _async_work = False
    update_progress(1.0)
    return result


async def send_host_datetime():
    """Broadcasts the current host date and time to the VSCP bus."""
    # pylint: enable=line-too-long
    global _async_work # pylint: disable=global-statement
    update_progress(0.0)
    if _async_work is False:
        _async_work = True
        vscp_msg = {
            'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
            'type':         {'id': None,    'name': 'DROP_NICKNAME'},
            'priority':     {'id': None,    'name': 'Lower'},
            'nickName':     _this_nickname,
            'isHardCoded':  False
            }
        update_progress(0.5)
        vscp_msg['data'] = [nickname]
        flags = 0x00
        if reset_keep_nickname is not None and True is reset_keep_nickname:
            flags |= (1 << 5)
        if set_storage_default is not None and True is set_storage_default:
            flags |= (1 << 6)
        if go_idle_stop is not None and True is go_idle_stop:
            flags |= (1 << 7)
        if 0x00 != flags:
            vscp_msg['data'] += [flags]
        if wait_time is not None:
            wait_time = max(min(0xFF, wait_time), 0x00)
            if 0x00 != wait_time:
                if 0x00 == flags:
                    vscp_msg['data'] += [0x00]
                vscp_msg['data'] += [wait_time]
        _message.send(vscp_msg)
        _async_work = False
    update_progress(1.0)


async def set_nickname(old_nickname: int, new_nickname: int) -> bool:
    """
    Attempts to change a node's nickname.

    Args:
        old_nickname: The current nickname of the target node.
        new_nickname: The desired new nickname.

    Returns:
        bool: True if the NICKNAME_ACCEPTED response was received, False otherwise.
    """
    global _async_work # pylint: disable=global-statement
    progress = 0.0
    update_progress(progress)
    result = False
    if _async_work is False:
        _async_work = True
        progress = 0.5
        update_progress(progress)
        _message.enable_feeder()
        vscp_msg = {
            'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
            'type':         {'id': None,    'name': 'SET_NICKNAME'},
            'priority':     {'id': None,    'name': 'Lower'},
            'nickName':     _this_nickname,
            'isHardCoded':  False,
            'data':         [old_nickname, new_nickname]
            }
        _message.send(vscp_msg)
        step = 0.5 / PROBE_RETRIES_LONG
        for _ in range(PROBE_RETRIES_LONG):
            await asyncio.sleep(PROBE_SLEEP)
            while _message.available() > 0:
                vscp_result = _message.pop_front()
                if vscp_result is not None:
                    result =    ((vscp_result['class']['name'] == vscp_msg['class']['name'])
                                and (vscp_result['type']['name'] == 'NICKNAME_ACCEPTED')
                                and (vscp_result['nickName'] == new_nickname)
                                )
                    if result is True:
                        break
            if result is True:
                break
            progress = progress + step
            update_progress(progress)
        _message.disable_feeder(True)
        _async_work = False
    update_progress(1.0)
    return result


async def get_matrix_info(nickname: int) -> dict | None:
    """
    Queries GET_MATRIX_INFO (Type 33) and waits for the response (Type 34).

    Mirrors `probe_node`: sends one request and collects the addressed
    GET_MATRIX_INFO_RESPONSE. The firmware always answers (rows == 0
    when the standard DM is disabled), so a missing response means the
    node is offline — not "no DM".

    Args:
        nickname: The nickname of the target node.

    Returns:
        dict | None: {'rows': int, 'offset': int, 'page': int}
        or None on timeout.
    """
    global _async_work # pylint: disable=global-statement
    has_parent = _async_work
    progress = 0.0
    step = 0.5 / PROBE_RETRIES_SHORT
    if _async_work is False:
        _async_work = True
        _message.enable_feeder()
        update_progress(0.0)
    result = None
    vscp_msg = {
        'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
        'type':         {'id': None,    'name': 'GET_MATRIX_INFO'},
        'priority':     {'id': None,    'name': 'Lower'},
        'nickName':     _this_nickname,
        'isHardCoded':  False,
        'data':         [nickname]
        }
    _message.send(vscp_msg)
    if not has_parent:
        progress = 0.5
        update_progress(progress)
    for _ in range(PROBE_RETRIES_SHORT):
        check = False
        await asyncio.sleep(PROBE_SLEEP)
        while _message.available() > 0:
            vscp_result = _message.pop_front()
            if vscp_result is not None:
                check = (   (vscp_result['class']['name'] == vscp_msg['class']['name'])
                        and (vscp_result['type']['name'] == 'GET_MATRIX_INFO_RESPONSE')
                        and (vscp_result['nickName'] == nickname)
                        )
                if check is True:
                    try:
                        data = list(vscp_result['data'])
                        rows = int(data[0]) if 0 < len(data) else 0
                        offset = int(data[1]) if 1 < len(data) else 0
                        page = ((int(data[2]) << 8) | int(data[3])) if 3 < len(data) else 0
                        result = {'rows': rows, 'offset': offset, 'page': page}
                    except (ValueError, TypeError, IndexError):
                        result = None
                    _message.flush()
                    break
        if not has_parent:
            progress = progress + step
            update_progress(progress)
        if check is True:
            break
    if not has_parent:
        _async_work = False
        _message.disable_feeder(True)
        update_progress(1.0)
    return result


async def _collect_extended_page_responses(nickname: int, page: int, expected_count: int, update_progress_callback: Callable[[float], None] | None = None) -> dict: # pylint: disable=line-too-long
    # pylint: disable=line-too-long
    """
    Collects EXTENDED_PAGE_RESPONSE messages from the device.

    Args:
        nickname: Target node nickname.
        page: Expected register page.
        expected_count: Number of expected response packets.
        update_progress_callback: Function called to update progress (accepts float).

    Returns:
        dict: Dictionary with indexes as keys and data as values.
    """
    # pylint: enable=line-too-long
    temp_result = {}
    all_data_received = False

    step = 0
    if update_progress_callback:
        step = 1.0 / PROBE_RETRIES_LONG

    for _ in range(PROBE_RETRIES_LONG):
        await asyncio.sleep(PROBE_SLEEP)
        while _message.available() > 0:
            vscp_result = _message.pop_front()
            try:
                if vscp_result is not None:
                    check = (   (vscp_result['class']['name'] == 'CLASS1.PROTOCOL')
                            and (vscp_result['type']['name'] == 'EXTENDED_PAGE_RESPONSE')
                            and (vscp_result['nickName'] == nickname)
                            and (page == int.from_bytes(bytes(vscp_result['data'][1:3]), 'big'))
                            )
                else:
                    check = False
            except (ValueError, TypeError):
                check = False

            if check is True:
                try:
                    if vscp_result is not None:
                        idx = int(vscp_result['data'][0])
                        temp_result[idx] = vscp_result['data'][4:]
                except (ValueError, TypeError):
                    pass
                all_data_received = len(temp_result) == expected_count

            if all_data_received is True:
                break

        if update_progress_callback:
            update_progress_callback(step)

        if all_data_received is True:
            break

    return temp_result


async def drop_nickname_reset_device(nickname: int,
                                     reset_keep_nickname: bool | None,
                                     set_storage_default: bool | None,
                                     go_idle_stop: bool | None,
                                     wait_time: int | None):
    # pylint: disable=line-too-long
    """
    Sends a DROP_NICKNAME event to a specific node, optionally configuring reset behavior.

    This function sends an event (Class 1, Type 8) that allows dropping a nickname,
    resetting the device, restoring factory defaults, or entering a low-power state.

    Args:
        nickname: The nickname of the target node.
        reset_keep_nickname: If True, the device should reset but keep its nickname.
        set_storage_default: If True, the device should restore its register/storage to factory defaults.
        go_idle_stop: If True, the device should enter idle/stop mode.
        wait_time: Time in seconds to wait before executing the action (0-255).
    """
    # pylint: enable=line-too-long
    global _async_work # pylint: disable=global-statement
    update_progress(0.0)
    if _async_work is False:
        _async_work = True
        vscp_msg = {
            'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
            'type':         {'id': None,    'name': 'DROP_NICKNAME'},
            'priority':     {'id': None,    'name': 'Lower'},
            'nickName':     _this_nickname,
            'isHardCoded':  False
            }
        update_progress(0.5)
        vscp_msg['data'] = [nickname]
        flags = 0x00
        if reset_keep_nickname is not None and True is reset_keep_nickname:
            flags |= (1 << 5)
        if set_storage_default is not None and True is set_storage_default:
            flags |= (1 << 6)
        if go_idle_stop is not None and True is go_idle_stop:
            flags |= (1 << 7)
        if 0x00 != flags:
            vscp_msg['data'] += [flags]
        if wait_time is not None:
            wait_time = max(min(0xFF, wait_time), 0x00)
            if 0x00 != wait_time:
                if 0x00 == flags:
                    vscp_msg['data'] += [0x00]
                vscp_msg['data'] += [wait_time]
        _message.send(vscp_msg)
        _async_work = False
    update_progress(1.0)


async def extended_page_write_register(nickname: int, page: int, register_id: int, reg_vals: list) -> list | None: # pylint: disable=line-too-long, too-many-locals
    # pylint: disable=line-too-long
    """
    Writes data to registers using the Extended Page Protocol.

    Supports writing up to 256 bytes by splitting into multiple messages.
    Returns the read-back so the caller can verify the write.

    Args:
        nickname: The target node.
        page: The register page (16-bit).
        register_id: The starting register ID (8-bit).
        reg_vals: A list of byte values to write (max 256).

    Returns:
        list: A list of bytes read back from the registers (response verification), or None if failed.
    """
    # pylint: disable=line-too-long
    global _async_work # pylint: disable=global-statement
    has_parent = _async_work
    progress = 0.0
    if _async_work is False:
        _async_work = True
        _message.enable_feeder()
        update_progress(progress)

    result = []

    reg_vals = [numb for numb in reg_vals if isinstance(numb, int) and 0 <= numb <= 0xFF]

    # Limit to the end of the page (limit to max 256 or less depending on start address)
    safe_reg_id = max(min(0xFF, register_id), 0)
    limit = 0x100 - safe_reg_id
    reg_vals = reg_vals[:limit]

    check = (   (max(min(0xFFFF, page), 0) == page)
            and (max(min(0xFF, register_id), 0) == register_id)
            and (len(reg_vals) > 0)
            )

    if check is True:
        chunks = [reg_vals[i:i + 4] for i in range(0, len(reg_vals), 4)]
        total_chunks = len(chunks)
        chunk_progress_step = 1.0 / total_chunks if total_chunks > 0 else 1.0

        current_reg_id = register_id

        for i, chunk in enumerate(chunks):
            vscp_msg = {
                'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
                'type':         {'id': None,    'name': 'EXTENDED_PAGE_WRITE'},
                'priority':     {'id': None,    'name': 'Lower'},
                'nickName':     _this_nickname,
                'isHardCoded':  False,
                'data':         [nickname] + list(page.to_bytes(2, 'big')) + [current_reg_id] + chunk
            }
            _message.send(vscp_msg)

            def sub_progress_updater(step_val):
                nonlocal progress
                if not has_parent:
                    scaled_step = step_val * chunk_progress_step
                    progress += scaled_step
                    update_progress(min(progress, 1.0))

            # Expect exactly 1 response packet for each write request
            responses = await _collect_extended_page_responses(nickname, page, 1, sub_progress_updater)

            # Retrieve data from index 0 (usually the write response has index 0 or matches the query index)
            # For EXTENDED_PAGE_WRITE, the response is usually not sequenced like in read,
            # so we check available keys.
            if responses:
                for key in sorted(responses.keys()):
                    result.extend(responses[key])
            else:
                # No response - error, aborting
                result = None
                break

            current_reg_id = (current_reg_id + len(chunk)) & 0xFF

            if not has_parent:
                progress = (i + 1) * chunk_progress_step
                update_progress(progress)

    if not has_parent:
        _async_work = False
        _message.disable_feeder(True)
        update_progress(1.0)

    return result


async def extended_page_read_register(nickname: int, page: int, register_id: int, number_of_regs: int | None = None) -> list | None: # pylint: disable=line-too-long
    # pylint: disable=line-too-long
    """
    Reads data from registers using the Extended Page Protocol.

    Args:
        nickname: The target node.
        page: The register page (16-bit).
        register_id: The starting register ID (8-bit).
        number_of_regs: Number of registers to read. Defaults to reading until end of page.
                                        0 means read 256 registers.

    Returns:
        list: A list of bytes read from the registers, or None if failed.
    """
    # pylint: enable=line-too-long
    global _async_work # pylint: disable=global-statement
    has_parent = _async_work
    progress = 0.0
    if _async_work is False:
        _async_work = True
        _message.enable_feeder()
        update_progress(progress)
    result = None
    check = (   (max(min(0xFFFF, page), 0) == page)
            and (max(min(0xFF, register_id), 0) == register_id)
            and (number_of_regs is None
                 or (number_of_regs is not None and (max(min(0xFF, number_of_regs), 0) == number_of_regs)) # pylint: disable=line-too-long
                )
            )
    if check is True:
        vscp_msg = {
            'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
            'type':         {'id': None,    'name': 'EXTENDED_PAGE_READ'},
            'priority':     {'id': None,    'name': 'Lower'},
            'nickName':     _this_nickname,
            'isHardCoded':  False,
            'data':         [nickname] + list(page.to_bytes(2, 'big')) + [register_id]
            }

        max_response_messages = 1
        if number_of_regs is not None:
            # 0 means 256 registers (0x100)
            count = number_of_regs if number_of_regs != 0 else 0x100
            # Limit to the end of the page
            count = int(min((0x100 - register_id), count))

            # Calculate the number of expected packets (4 bytes per packet)
            max_response_messages = int(((count - 1) / 4) + 1)
            vscp_msg['data'] += [number_of_regs]

        _message.send(vscp_msg)

        def sub_progress_updater(step_val):
            nonlocal progress
            if not has_parent:
                progress += step_val
                update_progress(min(progress, 1.0))

        temp_result = await _collect_extended_page_responses(
            nickname,
            page,
            max_response_messages,
            sub_progress_updater
        )

        if len(temp_result) == max_response_messages:
            result = []
            for idx in range(max_response_messages):
                if idx in temp_result:
                    result += temp_result[idx]

    if not has_parent:
        _async_work = False
        _message.disable_feeder(True)
        update_progress(1.0)
    return result


async def _firmware_enter_bootloader_mode(nickname: int, bootloader_type: int) -> tuple[int, int] | None: # pylint: disable=line-too-long
    """
    Commands a node to enter bootloader mode for firmware update.

    Internal function used by `firmware_upload`.

    Args:
        nickname: The target node.
        bootloader_type: Type of bootloader.

    Returns:
        dict: A tuple containing (flash_block_size, number_of_blocks) if successful, None otherwise.
    """
    result = None
    try: # pylint: disable=too-many-nested-blocks
        credentials = await extended_page_read_register(nickname, 0x00, 0x92, 2)
        if credentials is not None:
            reg_0x92 = credentials[0]
            reg_0x93 = credentials[1]
            credentials = await extended_page_read_register(nickname, 0x00, 0xD0, 8)
            vscp_msg = {
                    'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
                    'type':         {'id': None,    'name': 'ENTER_BOOT_LOADER'},
                    'priority':     {'id': None,    'name': 'Lowest'},
                    'nickName':     _this_nickname,
                    'isHardCoded':  False,
                    }
            if credentials is not None:
                vscp_msg['data'] = [nickname,          bootloader_type,    credentials[0], credentials[3], # pylint: disable=line-too-long
                                    credentials[5],    credentials[7],     reg_0x92,       reg_0x93]
                _message.send(vscp_msg)

            def _arm_predicate(vscp_result) -> bool:
                return (   (vscp_result['class']['name'] == vscp_msg['class']['name'])
                       and (vscp_result['nickName'] == nickname))

            def _match_fn(vscp_result) -> bool:
                done = False
                match vscp_result['type']['name']:
                    case 'ACK_BOOT_LOADER' | 'NACK_BOOT_LOADER':
                        done = True
                    case _:
                        pass
                return done

            reply = await _wait_for_ack(_arm_predicate, _match_fn, PROBE_RETRIES_LONG)
            if reply is not None:
                if 'ACK_BOOT_LOADER' == reply['type']['name']:
                    try:
                        flash_block_size = int.from_bytes(bytes(reply['data'][:4]), 'big') # pylint: disable=line-too-long
                        number_of_blocks = int.from_bytes(bytes(reply['data'][-4:]), 'big') # pylint: disable=line-too-long
                        result = (flash_block_size, number_of_blocks)
                    except ValueError:
                        pass
                _message.flush()
    except (ValueError, TypeError):
        pass
    return result


async def _firmware_send_start_data_block(nickname: int, block_id: int) -> bool:
    """
    Initiates the transmission of a firmware data block.

    Args:
        nickname: The target node.
        block_id: The index of the block.

    Returns:
        bool: True if acknowledged (ACK), False otherwise.
    """
    result = False
    vscp_msg = {
        'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
        'type':         {'id': None,    'name': 'START_BLOCK'},
        'priority':     {'id': None,    'name': 'Lowest'},
        'nickName':     _this_nickname,
        'isHardCoded':  False,
        'data':         list(block_id.to_bytes(4, 'big'))
        }
    _message.send(vscp_msg)

    def _arm_predicate(vscp_result) -> bool:
        return (   (vscp_result['class']['name'] == vscp_msg['class']['name'])
               and (vscp_result['nickName'] == nickname))

    def _match_fn(vscp_result) -> bool:
        done = False
        match vscp_result['type']['name']:
            case 'START_BLOCK_ACK' | 'START_BLOCK_NACK':
                done = True
            case _:
                pass
        return done

    reply = await _wait_for_ack(_arm_predicate, _match_fn, PROBE_RETRIES_LONG)
    if reply is not None:
        if 'START_BLOCK_ACK' == reply['type']['name']:
            result = True
        _message.flush()
    return result


async def _firmware_send_data_chunk(nickname: int, chunk_gap: int, chunk: list) -> bool:
    """Sends one chunk; True on ACK or silence (block CRC verifies).

    Args:
        nickname: The target node.
        chunk_gap: Delay before sending.
        chunk: Byte data to send.
    """
    result = False
    vscp_msg = {
        'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
        'type':         {'id': None,    'name': 'BLOCK_DATA'},
        'priority':     {'id': None,    'name': 'Lowest'},
        'nickName':     _this_nickname,
        'isHardCoded':  False,
        }
    await asyncio.sleep(chunk_gap)
    vscp_msg['data'] = chunk

    def _arm_predicate(vscp_result) -> bool:
        return (   (vscp_result['class']['name'] == 'CLASS1.PROTOCOL')
               and (vscp_result['nickName'] == nickname))

    def _match_fn(vscp_result) -> bool:
        done = False
        match vscp_result['type']['name']:
            case 'BLOCK_CHUNK_ACK' | 'BLOCK_CHUNK_NACK':
                done = True
            case _:
                pass
        return done

    retry = 0
    while retry < FIRMWARE_CHUNK_WRITE_RETRIES:
        norepeat = False
        retry += 1
        _message.send(vscp_msg)
        reply = await _wait_for_ack(_arm_predicate, _match_fn, PROBE_RETRIES_SHORT)
        if reply is None:
            # No ACK/NACK at all counts as sent; the block CRC verifies it.
            norepeat = True
        elif 'BLOCK_CHUNK_ACK' == reply['type']['name']:
            norepeat = True
        if norepeat is True:
            result = True
            retry = FIRMWARE_CHUNK_WRITE_RETRIES
    return result


async def _firmware_send_data_block(nickname: int, chunk_gap: int, block: list, progress: float, progress_chunk: float, # pylint: disable=line-too-long, too-many-locals
                              report_step: float | None = None, next_report_at: list | None = None) -> bool:
    """Sends a firmware block split into chunks, throttling GUI updates.

    Per-chunk Tk set() stalls the upload when the window loses focus
    (Windows coalesces the message pump); the bar moves at most ~100
    times per upload instead of once per chunk.

    Args:
        nickname: The target node.
        chunk_gap: Delay between chunks.
        block: The complete block data.
        progress: Current base progress.
        progress_chunk: Progress increment per chunk.
        report_step: Minimum progress delta between GUI
            updates. Defaults to progress_chunk (one update per block).
        next_report_at: Shared one-element threshold list
            carried across blocks of one upload; None reports once
            per block without shared state.

    Returns:
        bool: True if the entire block was successfully sent and verified.
    """
    result = False
    if report_step is None:
        report_step = progress_chunk
    block_crc = Calculator(Crc16.IBM_3740.value, True).checksum(bytes(block))
    chunks = int(len(block) / MAX_CAN_DLC)
    step = progress_chunk / chunks
    block_progress = progress
    for chunk in [block[i:i + MAX_CAN_DLC] for i in range(0, len(block), MAX_CAN_DLC)]:
        result = await _firmware_send_data_chunk(nickname, chunk_gap, chunk)
        if result is False:
            break
        block_progress = block_progress + step
        if next_report_at is not None and block_progress >= next_report_at[0]:
            update_progress(block_progress)
            next_report_at[0] += report_step
    if result is True:
        def _arm_predicate(vscp_result) -> bool:
            return (   (vscp_result['class']['name'] == 'CLASS1.PROTOCOL')
                   and (vscp_result['nickName'] == nickname))

        def _match_fn(vscp_result) -> bool:
            done = False
            match vscp_result['type']['name']:
                case 'BLOCK_DATA_ACK' | 'BLOCK_DATA_NACK':
                    done = True
                case _:
                    pass
            return done

        result = False
        reply = await _wait_for_ack(_arm_predicate, _match_fn, PROBE_RETRIES_LONG)
        if reply is not None:
            if 'BLOCK_DATA_ACK' == reply['type']['name']:
                try:
                    received_crc = int.from_bytes(bytes(reply['data'][:2]), 'big') # pylint: disable=line-too-long
                except ValueError:
                    received_crc = None
                if isinstance(received_crc, int) and received_crc == block_crc:
                    result = True
            _message.flush()
    return result


async def _firmware_send_program_data_block(nickname: int, block_id: int) -> bool:
    """
    Commands the node to program the recently received data block into flash.

    Args:
        nickname: The target node.
        block_id: The ID of the block to program.

    Returns:
        bool: True if programming was acknowledged, False otherwise.
    """
    result = False
    vscp_msg = {
        'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
        'type':         {'id': None,    'name': 'PROGRAM_BLOCK_DATA'},
        'priority':     {'id': None,    'name': 'Lowest'},
        'nickName':     _this_nickname,
        'isHardCoded':  False,
        'data':         list(block_id.to_bytes(4, 'big'))
        }
    _message.send(vscp_msg)

    def _arm_predicate(vscp_result) -> bool:
        return (   (vscp_result['class']['name'] == vscp_msg['class']['name'])
               and (vscp_result['nickName'] == nickname))

    def _match_fn(vscp_result) -> bool:
        done = False
        match vscp_result['type']['name']:
            case 'PROGRAM_BLOCK_DATA_ACK' | 'PROGRAM_BLOCK_DATA_NACK':
                done = True
            case _:
                pass
        return done

    reply = await _wait_for_ack(_arm_predicate, _match_fn, FIRMWARE_WRITE_ACK_CHECK_RETRIES)
    if reply is not None:
        if 'PROGRAM_BLOCK_DATA_ACK' == reply['type']['name']:
            try:
                if int.from_bytes(bytes(reply['data'][:4]), 'big') == block_id: # pylint: disable=line-too-long
                    result = True
            except ValueError:
                pass
        elif 'PROGRAM_BLOCK_DATA_NACK' == reply['type']['name']:
            # Any NACK ends the wait; block_id only decides success.
            pass
        _message.flush()
    return result


async def _firmware_activate_new_image(nickname: int, firmware_crc: int) -> bool:
    """Activates the uploaded image; True on ACK (or reboot with same ID).

    Args:
        nickname: The target node.
        firmware_crc: Checksum of the uploaded image.
    """
    result = False
    vscp_msg = {
        'class':        {'id': None,    'name': 'CLASS1.PROTOCOL'},
        'type':         {'id': None,    'name': 'ACTIVATE_NEW_IMAGE'},
        'priority':     {'id': None,    'name': 'Lowest'},
        'nickName':     _this_nickname,
        'isHardCoded':  False,
        'data':         list(firmware_crc.to_bytes(2, 'big'))
        }
    _message.send(vscp_msg)

    def _arm_predicate(vscp_result) -> bool:
        return (   (vscp_result['class']['name'] == vscp_msg['class']['name'])
               and (vscp_result['nickName'] == nickname))

    def _match_fn(vscp_result) -> bool:
        done = False
        match vscp_result['type']['name']:
            case 'ACTIVATE_NEW_IMAGE_ACK' | 'ACTIVATE_NEW_IMAGE_NACK' | 'NEW_NODE_ONLINE':
                done = True
            case _:
                pass
        return done

    reply = await _wait_for_ack(_arm_predicate, _match_fn, FIRMWARE_WRITE_ACK_CHECK_RETRIES)
    if reply is not None:
        if 'ACTIVATE_NEW_IMAGE_ACK' == reply['type']['name']:
            result = True
        elif 'NEW_NODE_ONLINE' == reply['type']['name']:
            try:
                if reply['data'][0] == nickname:
                    result = True
            except TypeError:
                pass
        _message.flush()
    return result


async def firmware_upload(nickname: int, firmware: list) -> bool: # pylint: disable=too-many-locals
    """Uploads firmware: enter bootloader, send blocks, verify, activate.

    Args:
        nickname: The target node ID.
        firmware: The firmware binary as a list of bytes.
    """
    global _async_work # pylint: disable=global-statement
    result = False
    progress = 0.0
    update_progress(progress)
    if _async_work is False: # pylint: disable=too-many-nested-blocks
        _async_work = True
        _message.enable_feeder()
        bootloader_type = 0x00
        device_block_params = await _firmware_enter_bootloader_mode(nickname, bootloader_type)
        progress = 0.02
        update_progress(progress)
        if device_block_params is not None:
            flash_block_size = device_block_params[0]
            number_of_blocks = device_block_params[1]
            block_gap = len(firmware) % flash_block_size
            if 0 != block_gap:
                firmware.extend(FIRMWARE_FLASH_ERASED_VALUE for _ in range(flash_block_size - block_gap)) # pylint: disable=line-too-long
            firmware_crc = Calculator(Crc16.IBM_3740.value, True).checksum(bytes(firmware))
            blocks_to_program = int(len(firmware) / flash_block_size)
            if blocks_to_program <= number_of_blocks:
                step = 0.96 / blocks_to_program
                # Throttled to ~100 bar updates per upload.
                report_step = 0.96 / 100
                next_report_at = [progress + report_step]
                success = False
                for idx, block in enumerate([firmware[i:i + flash_block_size] for i in range(0, len(firmware), flash_block_size)]): # pylint: disable=line-too-long
                    retry = 0
                    while retry < FIRMWARE_BLOCK_WRITE_RETRIES:
                        chunk_gap = PROBE_SLEEP * (1 << retry)
                        retry += 1
                        success = await _firmware_send_start_data_block(nickname, idx)
                        if success is True:
                            success = await _firmware_send_data_block(nickname, int(chunk_gap), block, progress, step, # pylint: disable=line-too-long
                                                                      report_step, next_report_at)
                        else:
                            await asyncio.sleep(BLOCK_WRITE_GAP)
                        if success is True:
                            success = await _firmware_send_program_data_block(nickname, idx)
                        if success is True:
                            break
                    progress = progress + step
                    if progress >= next_report_at[0]:
                        update_progress(progress)
                        next_report_at[0] += report_step
                    if success is False:
                        break
                update_progress(0.98)
                if success is True:
                    result = await _firmware_activate_new_image(nickname, firmware_crc)
        _message.disable_feeder(True)
        _async_work = False
    update_progress(1.0)
    return result
