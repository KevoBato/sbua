#pragma once
// SBUA build of EmulationStation: the service keys Batocera's own build compiles in
// (keys.txt in batocera.linux, not public) are read at run time instead, from
// /userdata/system/add-ons/steamgriddb/keys.txt, one KEY=value per line, the same names as
// Batocera's keys.txt.sample:
//
//   SCREENSCRAPER_DEV_LOGIN=devid=...&devpassword=...
//   GAMESDB_APIKEY=...
//   HFS_DEV_LOGIN=user:password
//   CHEEVOS_DEV_LOGIN=z=<RetroAchievements user>&y=<that user's web API key>
//
// A feature whose key is missing is left out of the menus (see sbuaHasKey).
// Force-included in every source file (-include), so the #ifdef checks in ES see the names.

#include <fstream>
#include <map>
#include <string>

inline const std::map<std::string, std::string>& sbuaKeys()
{
	static const std::map<std::string, std::string> keys = []
	{
		std::map<std::string, std::string> found;
		std::ifstream file("/userdata/system/add-ons/steamgriddb/keys.txt");
		std::string line;
		while (std::getline(file, line))
		{
			while (!line.empty() && (line.back() == '\r' || line.back() == ' '))
				line.pop_back();
			if (line.empty() || line[0] == '#')
				continue;
			auto eq = line.find('=');
			if (eq != std::string::npos && eq + 1 < line.size())
				found[line.substr(0, eq)] = line.substr(eq + 1);
		}
		return found;
	}();
	return keys;
}

inline std::string sbuaKey(const char* name)
{
	auto it = sbuaKeys().find(name);
	return it == sbuaKeys().end() ? std::string() : it->second;
}

inline bool sbuaHasKey(const char* name) { return !sbuaKey(name).empty(); }

#define SCREENSCRAPER_DEV_LOGIN sbuaKey("SCREENSCRAPER_DEV_LOGIN")
#define GAMESDB_APIKEY sbuaKey("GAMESDB_APIKEY")
#define HFS_DEV_LOGIN sbuaKey("HFS_DEV_LOGIN")
#define CHEEVOS_DEV_LOGIN sbuaKey("CHEEVOS_DEV_LOGIN")
