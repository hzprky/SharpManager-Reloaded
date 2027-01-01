// SharpManager Arduino firmware
// Copyright 2024 Wayne Venables / Codaris Computing (SharpManager)
// Copyright 2026 Philippe Cavenel (macOS V5.2 application, protocol code, Linux port, firmware changes)
// Copyright 2026-2027 Christian Becker (SharpManager Reloaded)
// Licensed under the Apache License, Version 2.0; see LICENSE and NOTICE in the top folder of the package.

#pragma once
#ifndef __TAPE_H__
#define __TAPE_H__

namespace Tape
{
    /**
     * @brief Loads data from the serial port to the pocket computer
     */
    void Load();

    /**
     * @brief Sends one block of the E series (PC-E500, PC-E220) to the pocket computer
     */
    void LoadE();

    /**
     * @brief Receives one block of the E series (PC-E500, PC-E220) from the pocket computer
     */
    void SaveE();

    /**
     * @brief Saves data from pocket computer
     */
    void Save();
}


#endif