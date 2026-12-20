#pragma once
#ifndef ES_APP_SCRAPERS_STEAMGRIDDB_SCRAPER_H
#define ES_APP_SCRAPERS_STEAMGRIDDB_SCRAPER_H

#include "scrapers/Scraper.h"

// SteamGridDB (https://www.steamgriddb.com): box art (grids), logos and hero banners.
// Needs the user's own API key (www.steamgriddb.com/profile/preferences/api), entered in the
// scraper's ACCOUNTS page.
class SteamGridDBScraper : public Scraper
{
public:
	void generateRequests(const ScraperSearchParams& params,
		std::queue<std::unique_ptr<ScraperRequest>>& requests,
		std::vector<ScraperSearchResult>& results) override;

	bool isSupportedPlatform(SystemData* system) override;
	const std::set<ScraperMediaSource>& getSupportedMedias() override;
	int getThreadCount(std::string& result) override { return 2; }

	static std::string getApiKey();
};

// One game: the lookup (by Steam app id, or a name search), then the game's grids, heroes and
// logos as dependencies of the same request.
class SteamGridDBRequest : public ScraperHttpRequest
{
public:
	SteamGridDBRequest(std::vector<ScraperSearchResult>& resultsWrite, const std::string& url, HttpReqOptions* options, bool byAppId)
		: ScraperHttpRequest(resultsWrite, url, options), mByAppId(byAppId), mGameId(0)
	{
	}

protected:
	void preProcess(const std::string& response) override;
	bool process(const std::string& response, std::vector<ScraperSearchResult>& results) override;

private:
	bool mByAppId;
	int mGameId;
	std::string mName;
};

#endif // ES_APP_SCRAPERS_STEAMGRIDDB_SCRAPER_H
