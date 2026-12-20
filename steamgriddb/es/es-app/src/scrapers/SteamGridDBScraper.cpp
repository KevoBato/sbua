#include "scrapers/SteamGridDBScraper.h"

#include <fstream>
#include <regex>

#include "FileData.h"
#include "LocaleES.h"
#include "Log.h"
#include "Settings.h"
#include "SystemData.h"
#include "utils/FileSystemUtil.h"
#include "utils/StringUtil.h"

#include <rapidjson/document.h>
#include <rapidjson/error/en.h>

using namespace rapidjson;

#define STEAMGRIDDB_API "https://www.steamgriddb.com/api/v2"

namespace
{
	// The Steam app id of a Steam game: SBUA's launchers are named <appid>_<name>.sh, Batocera's
	// .steam files hold a steam://rungameid/<appid> link.
	std::string steamAppId(const ScraperSearchParams& params)
	{
		if (params.system == nullptr || params.game == nullptr || params.system->getName() != "steam")
			return "";

		std::string path = params.game->getPath();
		std::smatch m;
		std::string stem = Utils::FileSystem::getStem(path);
		if (std::regex_match(stem, m, std::regex("^([0-9]+)(_.*)?$")))
			return m[1];

		if (Utils::String::toLower(Utils::FileSystem::getExtension(path)) == ".steam")
		{
			std::ifstream file(path);
			std::string line;
			while (std::getline(file, line))
				if (std::regex_search(line, m, std::regex("rungameid/([0-9]+)")))
					return m[1];
		}

		return "";
	}

	// The first image of a grids/heroes/logos answer.
	std::string firstUrl(const std::string& response)
	{
		if (response.empty())
			return "";

		Document doc;
		doc.Parse(response.c_str());
		if (doc.HasParseError() || !doc.IsObject() || !doc.HasMember("data") || !doc["data"].IsArray())
			return "";

		for (auto& item : doc["data"].GetArray())
			if (item.IsObject() && item.HasMember("url") && item["url"].IsString())
				return item["url"].GetString();

		return "";
	}

	std::string format(const std::string& url)
	{
		std::string ext = Utils::String::toLower(Utils::FileSystem::getExtension(url));
		return ext == ".jpg" || ext == ".jpeg" || ext == ".webp" ? ext : ".png";
	}

	bool wantsFanArt()
	{
		return Settings::getInstance()->getBool("ScrapeFanart") || Settings::getInstance()->getString("ScrapperImageSrc") == "fanart";
	}
}

std::string SteamGridDBScraper::getApiKey()
{
	std::string key = Utils::String::trim(Settings::getInstance()->getString("SteamGridDBApiKey"));
	if (!key.empty())
		return key;

	// The key the SBUA Steam add-on uses for its launchers' artwork.
	for (auto path : { "/userdata/system/add-ons/steamgriddb/apikey", "/userdata/system/add-ons/steam/steamgriddb.key" })
	{
		std::ifstream file(path);
		std::string line;
		if (std::getline(file, line) && !Utils::String::trim(line).empty())
			return Utils::String::trim(line);
	}

	return "";
}

void SteamGridDBScraper::generateRequests(const ScraperSearchParams& params,
	std::queue<std::unique_ptr<ScraperRequest>>& requests, std::vector<ScraperSearchResult>& results)
{
	std::string key = getApiKey();
	if (key.empty())
	{
		if (!params.isManualScrape)
			throw std::runtime_error(_("STEAMGRIDDB API KEY MISSING: SET IT IN SCRAPER SETTINGS > ACCOUNTS"));

		return;
	}

	HttpReqOptions options;
	options.customHeaders.push_back("Authorization: Bearer " + key);
	options.customHeaders.push_back("Accept: application/json");

	// A Steam game by its app id first; the name search when SteamGridDB does not know the id.
	std::string appId = steamAppId(params);
	if (!appId.empty() && params.nameOverride.empty())
		requests.push(std::unique_ptr<ScraperRequest>(new SteamGridDBRequest(results, STEAMGRIDDB_API "/games/steam/" + appId, &options, true)));

	std::string name = params.nameOverride;
	if (name.empty())
		name = params.game->getName();
	if (name.empty())
		name = Utils::FileSystem::getStem(params.game->getPath());
	name = Utils::String::trim(Utils::String::removeParenthesis(name));
	if (name.empty())
		return;

	requests.push(std::unique_ptr<ScraperRequest>(new SteamGridDBRequest(results, STEAMGRIDDB_API "/search/autocomplete/" + HttpReq::urlEncode(name), &options, false)));
}

bool SteamGridDBScraper::isSupportedPlatform(SystemData* system)
{
	return system != nullptr;
}

const std::set<Scraper::ScraperMediaSource>& SteamGridDBScraper::getSupportedMedias()
{
	static std::set<ScraperMediaSource> mdds = {
		ScraperMediaSource::Box2d,
		ScraperMediaSource::Wheel,
		ScraperMediaSource::Marquee,
		ScraperMediaSource::FanArt
	};

	return mdds;
}

void SteamGridDBRequest::preProcess(const std::string& response)
{
	Document doc;
	doc.Parse(response.c_str());
	if (doc.HasParseError() || !doc.IsObject() || !doc.HasMember("data"))
		return;

	const Value& data = doc["data"];
	const Value* game = nullptr;
	if (mByAppId && data.IsObject())
		game = &data;
	else if (!mByAppId && data.IsArray() && data.Size() > 0 && data[0].IsObject())
		game = &data[0];

	if (game == nullptr || !game->HasMember("id") || !(*game)["id"].IsInt())
		return;

	mGameId = (*game)["id"].GetInt();
	if (game->HasMember("name") && (*game)["name"].IsString())
		mName = (*game)["name"].GetString();

	std::string id = std::to_string(mGameId);
	auto settings = Settings::getInstance();

	// Portrait box art (600x900, the Steam library size) for the image and the box.
	if (settings->getString("ScrapperImageSrc") == "box-2D" || settings->getString("ScrapperThumbSrc") == "box-2D")
		mDependencyQueue.push({ "grid", STEAMGRIDDB_API "/grids/game/" + id + "?dimensions=600x900,342x482,660x930&types=static&mimes=image/png,image/jpeg&nsfw=false&humor=false" });

	if (wantsFanArt())
		mDependencyQueue.push({ "hero", STEAMGRIDDB_API "/heroes/game/" + id + "?types=static&mimes=image/png,image/jpeg&nsfw=false&humor=false" });

	if (!settings->getString("ScrapperLogoSrc").empty())
		mDependencyQueue.push({ "logo", STEAMGRIDDB_API "/logos/game/" + id + "?types=static&mimes=image/png&nsfw=false&humor=false" });
}

bool SteamGridDBRequest::process(const std::string& response, std::vector<ScraperSearchResult>& results)
{
	if (mGameId == 0)
		return true;

	ScraperSearchResult result("SteamGridDB");
	if (!mName.empty())
		result.mdl.set(MetaDataId::Name, mName);

	auto settings = Settings::getInstance();
	std::string grid = firstUrl(getDependencyResponse("grid"));
	std::string hero = firstUrl(getDependencyResponse("hero"));
	std::string logo = firstUrl(getDependencyResponse("logo"));

	std::string imageSrc = settings->getString("ScrapperImageSrc");
	if (imageSrc == "box-2D" && !grid.empty())
		result.urls[MetaDataId::Image] = ScraperSearchItem(grid, format(grid));
	else if (imageSrc == "fanart" && !hero.empty())
		result.urls[MetaDataId::Image] = ScraperSearchItem(hero, format(hero));

	if (settings->getString("ScrapperThumbSrc") == "box-2D" && imageSrc != "box-2D" && !grid.empty())
		result.urls[MetaDataId::Thumbnail] = ScraperSearchItem(grid, format(grid));

	if (!logo.empty())
		result.urls[MetaDataId::Marquee] = ScraperSearchItem(logo, format(logo));

	if (settings->getBool("ScrapeFanart") && !hero.empty())
		result.urls[MetaDataId::FanArt] = ScraperSearchItem(hero, format(hero));

	LOG(LogDebug) << "SteamGridDB: game " << mGameId << " (" << mName << "), " << result.urls.size() << " media";
	results.push_back(result);
	return true;
}
