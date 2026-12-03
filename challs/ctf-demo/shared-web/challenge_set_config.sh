#
#
# Update .env file
#

cp env.default .env
sed -i -e "s/__SITETITLE__/\"Hack la planète\"/g" .env

