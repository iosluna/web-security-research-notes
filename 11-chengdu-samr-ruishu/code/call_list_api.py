from list_api import fetch_list


def main():
    response = fetch_list()
    print(response.text)
    print(response)


if __name__ == "__main__":
    main()

