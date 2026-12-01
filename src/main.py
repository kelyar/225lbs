import boto3

def main():
     bedrock_client = boto3.client(service_name="bedrock")
     boto3.logger.info("Done")


if __name__ == "__main__":
    main()
